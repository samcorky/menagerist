"""The enrichment module's way to keep a source's picture on an item: as a file."""

import contextlib
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.http.content_sniffing import sniff_and_rechain
from app.modules.enrichment.ports.item_pictures import HeldPictures
from app.modules.media.adapters.api.dependencies import (
    get_delete_media_use_case,
    get_list_node_media_use_case,
    get_set_media_cover_use_case,
    get_upload_and_attach_use_case,
)
from app.modules.media.application.delete_media import DeleteMediaCommand
from app.modules.media.application.list_node_media import ListNodeMediaQuery
from app.modules.media.application.set_media_cover import SetMediaCoverCommand
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.errors import MediaAssetNotFoundError
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.domain.media_history import Origin
from app.platform.config.media import MediaSettings, get_media_settings

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, Sequence

    from app.modules.enrichment.ports.item_pictures import SavedPicture
    from app.modules.media.application.delete_media import DeleteMedia
    from app.modules.media.application.list_node_media import ListNodeMedia
    from app.modules.media.application.set_media_cover import SetMediaCover
    from app.modules.media.application.upload_and_attach_media import (
        UploadAndAttachMedia,
    )
    from app.shared_kernel.actor import Actor


class MediaItemPictures:
    """Keeps a picture as a file attached to the item, through media's own use cases.

    The upload is checked like any other (the item must be the actor's to change, and
    the type and size must be allowed), so a source's picture can get no further than
    a person's own upload could.
    """

    def __init__(
        self,
        upload: UploadAndAttachMedia,
        cover: SetMediaCover,
        settings: MediaSettings,
        listing: ListNodeMedia,
        deleting: DeleteMedia,
    ) -> None:
        self._upload = upload
        self._cover = cover
        self._settings = settings
        self._listing = listing
        self._deleting = deleting

    async def save(
        self,
        actor: Actor,
        item_id: uuid.UUID,
        picture: SavedPicture,
        *,
        field_key: str | None,
        as_cover: bool,
        group_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """Attach the picture to the item and, if asked, make it the cover."""
        origin = (
            None if group_id is None else Origin(cause="enrichment", group_id=group_id)
        )

        async def chunks() -> AsyncGenerator[bytes]:
            yield picture.data

        sniffed, stream = await sniff_and_rechain(chunks())
        attachment = await self._upload.handle(
            UploadAndAttachMediaCommand(
                filename=picture.filename,
                content_type=picture.content_type,
                stream=stream,
                sniffed_content_type=sniffed,
                target_type=AttachmentTarget.NODE,
                target_id=item_id,
                field_key=field_key,
                max_size=self._settings.max_upload_size,
                source_provider=picture.provider,
                source_ref=picture.ref,
                origin=origin,
            ),
            actor,
        )
        if as_cover:
            # Moving the flag replaces any cover the item has, as setting one does.
            await self._cover.handle(
                SetMediaCoverCommand(
                    asset_id=attachment.asset_id,
                    target_type=AttachmentTarget.NODE,
                    target_id=item_id,
                    origin=origin,
                ),
                actor,
            )
        return attachment.asset_id

    async def held(self, actor: Actor, item_id: uuid.UUID) -> HeldPictures:
        """The source pictures the item holds, and whether it has a cover."""
        files = await self._listing.handle(ListNodeMediaQuery(target_id=item_id), actor)
        return HeldPictures(
            from_sources=frozenset(
                (entry.asset.source_provider, entry.asset.source_ref)
                for entry in files
                if entry.asset.source_provider and entry.asset.source_ref
            ),
            has_cover=any(
                entry.attribute_key == AttachmentKey.COVER for entry in files
            ),
        )

    async def remove(self, actor: Actor, file_ids: Sequence[uuid.UUID]) -> None:
        """Delete the files, skipping any the person has already deleted."""
        for file_id in file_ids:
            with contextlib.suppress(MediaAssetNotFoundError):
                await self._deleting.handle(DeleteMediaCommand(asset_id=file_id), actor)


def get_enrichment_item_pictures(
    upload: Annotated[UploadAndAttachMedia, Depends(get_upload_and_attach_use_case)],
    cover: Annotated[SetMediaCover, Depends(get_set_media_cover_use_case)],
    settings: Annotated[MediaSettings, Depends(get_media_settings)],
    listing: Annotated[ListNodeMedia, Depends(get_list_node_media_use_case)],
    deleting: Annotated[DeleteMedia, Depends(get_delete_media_use_case)],
) -> MediaItemPictures:
    """Provide the picture saver for a request."""
    return MediaItemPictures(upload, cover, settings, listing, deleting)
