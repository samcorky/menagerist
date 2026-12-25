"""The transfer module's way to attach a bundle's files: as the person's own uploads."""

from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.example_targets import build_cover_stores
from app.entrypoints.api.shared.http.content_sniffing import sniff_and_rechain
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.media.adapters.imaging.pillow_processor import PillowImageProcessor
from app.modules.media.adapters.policy.content_type_attachment_policy import (
    ContentTypeAttachmentPolicy,
)
from app.modules.media.adapters.storage.local_filesystem import (
    LocalFilesystemMediaStorage,
)
from app.modules.media.application.setting_keys import REMOVE_PHOTO_LOCATION
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMedia,
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.domain.media_history import Origin
from app.platform.config.media import get_media_settings
from app.shared_kernel.errors import DomainError

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.entrypoints.api.shared.bridges.example_targets import CoverStores
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.modules.transfer.domain.bundle_archive import ArchivedAttachment
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


class MediaPackTarget:
    """Implements `MediaTarget` with media's own upload, run as `actor`.

    Every file is checked like an upload: its type by its bytes, its size, and that the
    item is the person's to change. A photo's position goes if they have asked for that.
    So a zip can add nothing a person could not.
    """

    def __init__(
        self,
        stores: CoverStores,
        actor: Actor,
        *,
        storage: MediaStoragePort,
        max_size: int,
        removes_location: Callable[[], Awaitable[bool]],
        access: AccessGuard | None = None,
    ) -> None:
        self._stores = stores
        self._actor = actor
        self._storage = storage
        self._max_size = max_size
        self._removes_location = removes_location
        self._access = access or get_access_guard()

    async def attach(
        self,
        file: ArchivedAttachment,
        *,
        content_type: str,
        entity_id: uuid.UUID,
        chunks: AsyncGenerator[bytes],
    ) -> str | None:
        """Upload and attach the file; a refusal comes back as its message."""
        sniffed, stream = await sniff_and_rechain(chunks)
        async with self._stores.targets() as targets:
            upload = UploadAndAttachMedia(
                self._stores.uow(),
                self._access,
                self._storage,
                ContentTypeAttachmentPolicy(),
                PillowImageProcessor(),
                targets,
            )
            try:
                await upload.handle(
                    UploadAndAttachMediaCommand(
                        filename=file.filename,
                        content_type=content_type,
                        stream=stream,
                        sniffed_content_type=sniffed,
                        target_type=(
                            AttachmentTarget.NODE
                            if file.connection is None
                            else AttachmentTarget.EDGE
                        ),
                        target_id=entity_id,
                        attribute_key=AttachmentKey.COVER if file.cover else None,
                        field_key=file.field_key,
                        max_size=self._max_size,
                        source_provider=file.source_provider,
                        source_ref=file.source_ref,
                        remove_location=await self._removes_location(),
                        origin=Origin(cause="import"),
                    ),
                    self._actor,
                )
            except DomainError as error:
                return str(error)
            finally:
                await chunks.aclose()
        return None


def build_media_pack_target(
    session_factory: async_sessionmaker[AsyncSession], actor: Actor
) -> MediaPackTarget:
    """The target over the instance's own media storage."""
    settings = get_media_settings()
    # One reader for the whole import, which reads the person's settings once.
    reader = get_settings_reader()
    return MediaPackTarget(
        build_cover_stores(session_factory),
        actor,
        storage=LocalFilesystemMediaStorage(settings.storage_path),
        max_size=settings.max_upload_size,
        removes_location=lambda: reader.get(REMOVE_PHOTO_LOCATION, user_id=actor.id),
    )
