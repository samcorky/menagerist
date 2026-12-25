import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import AttachmentTarget, MediaAttachment
from app.modules.media.ports.unit_of_work import MediaRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class ListAttachedFilesQuery:
    """Several items or connections, of one kind."""

    target_ids: tuple[uuid.UUID, ...]
    target_type: AttachmentTarget = AttachmentTarget.NODE


class ListAttachedFiles(
    QueryHandler[
        MediaRepos, ListAttachedFilesQuery, list[tuple[MediaAttachment, MediaAsset]]
    ]
):
    """Return every file on the targets, in the order they were attached.

    For an export, which asks about many items at once.
    """

    access: ClassVar[Access] = Content(MediaPermission.ITEM_READ)

    async def _handle(
        self, query: ListAttachedFilesQuery, actor: Actor
    ) -> list[tuple[MediaAttachment, MediaAsset]]:
        """Read them in one query, leaving out what the person may not see."""
        return await self._repos.attachments.list_files(
            query.target_type, query.target_ids, scope=self.scope(actor)
        )
