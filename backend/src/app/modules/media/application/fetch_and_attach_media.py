import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMedia,
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.errors import (
    LinkNotFoundError,
    LinkUnreachableError,
    MediaFileTooLargeError,
    NotAFileError,
)
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.errors import noted
from app.shared_kernel.outbound_http import OutboundFailure, OutboundService
from app.shared_kernel.outbound_reply import OutboundReplyError, checked_get

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from app.modules.media.domain.media_attachment import MediaAttachment
    from app.modules.media.ports.content_sniffer import ContentSniffer
    from app.modules.media.ports.item_links import ItemLinks
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.outbound_http import OutboundHttp

logger = structlog.get_logger()

# What a file kept from a link may be named: the item's name and the field's label,
# with anything a file system or a download header could stumble on taken out.
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


@dataclass(kw_only=True)
class FetchAndAttachMediaCommand:
    """Keep a copy of the file one of an item's link fields points to."""

    target_id: uuid.UUID
    field: str
    max_size: int


class FetchAndAttachMedia(UseCase[FetchAndAttachMediaCommand, "MediaAttachment"]):
    """Fetch the file an item's link holds and attach it to the item's files.

    Only an address already in one of the item's link fields is fetched, never one
    sent with the request, and only through the outbound client, which reads the
    public internet alone. Its type is told by its first bytes, never by its address
    or the type the server claims, and it is kept as any upload is, with the same
    limits and checks.
    """

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    def __init__(
        self,
        guard: AccessGuard,
        links: ItemLinks,
        http: OutboundHttp,
        sniffer: ContentSniffer,
        upload: UploadAndAttachMedia,
    ) -> None:
        """Initialise with the guard, the item links, the client, sniffer and upload."""
        self._guard = guard
        self._links = links
        self._http = http.for_service(OutboundService.LINKED_FILE)
        self._sniffer = sniffer
        self._upload = upload

    async def _handle(
        self, command: FetchAndAttachMediaCommand, actor: Actor
    ) -> MediaAttachment:
        """Read the link, fetch what it points to, and attach it as a file."""
        link = await self._links.link(
            command.target_id, command.field, scope=self.scope(actor)
        )
        if link is None:
            msg = "This item has no web address in that field."
            raise LinkNotFoundError(msg)
        try:
            response = await checked_get(
                self._http, link.url, host=None, max_bytes=command.max_size
            )
        except OutboundReplyError as exc:
            if exc.failure is OutboundFailure.TOO_LARGE:
                msg = "That file is larger than uploads may be."
                raise noted(MediaFileTooLargeError(msg), "fetch a link") from exc
            msg = "That address couldn't be read just now. Try again later."
            raise noted(LinkUnreachableError(msg), "fetch a link") from exc
        sniffed = self._sniffer.sniff(response.body[:8192])
        if sniffed is None:
            msg = "That address is a web page, not a file."
            raise NotAFileError(msg)

        body = response.body

        async def chunks() -> AsyncGenerator[bytes]:
            yield body

        name = " ".join(_UNSAFE.sub(" ", link.name).split()) or "Linked file"
        attachment = await self._upload.handle(
            UploadAndAttachMediaCommand(
                filename=f"{name[:120]}.{sniffed.extension}",
                content_type=sniffed.content_type,
                stream=chunks(),
                sniffed_content_type=sniffed.content_type,
                target_type=AttachmentTarget.NODE,
                target_id=command.target_id,
                max_size=command.max_size,
            ),
            actor,
        )
        logger.info(
            "linked file kept",
            item_id=command.target_id,
            field=command.field,
            content_type=sniffed.content_type,
        )
        return attachment
