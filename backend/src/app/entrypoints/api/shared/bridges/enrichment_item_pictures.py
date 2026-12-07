"""The enrichment module's way to keep a source's picture on an item: as a file."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.http.content_sniffing import sniff_and_rechain
from app.modules.media.adapters.api.dependencies import (
    get_set_media_cover_use_case,
    get_upload_and_attach_use_case,
)
from app.modules.media.application.set_media_cover import SetMediaCoverCommand
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.platform.config.media import MediaSettings, get_media_settings

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator

    from app.modules.enrichment.ports.item_pictures import SavedPicture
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
    ) -> None:
        self._upload = upload
        self._cover = cover
        self._settings = settings

    async def save(
        self,
        actor: Actor,
        item_id: uuid.UUID,
        picture: SavedPicture,
        *,
        field_key: str | None,
        as_cover: bool,
    ) -> uuid.UUID:
        """Attach the picture to the item and, if asked, make it the cover."""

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
                ),
                actor,
            )
        return attachment.asset_id


def get_enrichment_item_pictures(
    upload: Annotated[UploadAndAttachMedia, Depends(get_upload_and_attach_use_case)],
    cover: Annotated[SetMediaCover, Depends(get_set_media_cover_use_case)],
    settings: Annotated[MediaSettings, Depends(get_media_settings)],
) -> MediaItemPictures:
    """Provide the picture saver for a request."""
    return MediaItemPictures(upload, cover, settings)
