"""The transfer module's way to the person's files: to attach them and to read them."""

import asyncio
import hashlib
from tempfile import SpooledTemporaryFile
from typing import TYPE_CHECKING, Annotated

import filetype  # type: ignore[import-untyped]
from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.example_targets import build_cover_stores
from app.entrypoints.api.shared.bridges.media_history import build_item_history
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.content_sniffing import sniff_and_rechain
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.media.adapters.imaging.pillow_processor import PillowImageProcessor
from app.modules.media.adapters.policy.content_type_attachment_policy import (
    ContentTypeAttachmentPolicy,
)
from app.modules.media.adapters.storage.local_filesystem import (
    LocalFilesystemMediaStorage,
)
from app.modules.media.application.list_attached_files import (
    ListAttachedFiles,
    ListAttachedFilesQuery,
)
from app.modules.media.application.set_media_cover import (
    SetMediaCover,
    SetMediaCoverCommand,
)
from app.modules.media.application.setting_keys import REMOVE_PHOTO_LOCATION
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMedia,
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.domain.media_history import Origin
from app.modules.transfer.ports.targets import OpenedFile, SourceFile
from app.platform.config.media import get_media_settings
from app.platform.database import get_session_factory
from app.shared_kernel.errors import DomainError

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.entrypoints.api.shared.bridges.example_targets import CoverStores
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.modules.transfer.domain.bundle_archive import ArchivedAttachment
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


_CHUNK = 1024 * 1024
# A file up to this size is copied in memory, a larger one on disk.
_IN_MEMORY = 8 * 1024 * 1024
# Enough of a file to tell what it is.
_SNIFFED = 8192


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
        run_id: uuid.UUID | None = None,
    ) -> None:
        self._origin = Origin(cause="import", run_id=run_id)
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
                        origin=self._origin,
                    ),
                    self._actor,
                )
            except DomainError as error:
                return str(error)
            finally:
                await chunks.aclose()
        return None

    async def make_cover(self, file: SourceFile) -> str | None:
        """Set the item's cover to a file it has, as the person would."""
        try:
            await SetMediaCover(self._stores.uow(), self._access).handle(
                SetMediaCoverCommand(
                    asset_id=file.asset_id,
                    target_type=AttachmentTarget.NODE,
                    target_id=file.entity_id,
                    origin=self._origin,
                ),
                self._actor,
            )
        except DomainError as error:
            return str(error)
        return None

    async def checksum_without_location(
        self, chunks: AsyncGenerator[bytes]
    ) -> str | None:
        """Take the position out as an upload does, and give the checksum of that."""
        data = b"".join([chunk async for chunk in chunks])
        clean = await asyncio.to_thread(PillowImageProcessor.remove_location, data)
        return None if clean is None else hashlib.sha256(clean).hexdigest()


def build_media_pack_target(
    session_factory: async_sessionmaker[AsyncSession],
    actor: Actor,
    run_id: uuid.UUID | None = None,
) -> MediaPackTarget:
    """The target over the instance's own media storage, for the import `run_id`."""
    settings = get_media_settings()
    # One reader for the whole import, which reads the person's settings once.
    reader = get_settings_reader()
    return MediaPackTarget(
        build_cover_stores(session_factory, build_item_history),
        actor,
        storage=LocalFilesystemMediaStorage(settings.storage_path),
        max_size=settings.max_upload_size,
        removes_location=lambda: reader.get(REMOVE_PHOTO_LOCATION, user_id=actor.id),
        run_id=run_id,
    )


class MediaPackSource:
    """Implements `MediaSource` over the originals the person may see."""

    def __init__(
        self,
        stores: CoverStores,
        actor: Actor,
        *,
        storage: MediaStoragePort,
        access: AccessGuard | None = None,
    ) -> None:
        self._stores = stores
        self._actor = actor
        self._storage = storage
        self._access = access or get_access_guard()
        self._images = PillowImageProcessor()

    async def list_files(
        self, *, item_ids: Sequence[uuid.UUID], connection_ids: Sequence[uuid.UUID]
    ) -> list[SourceFile]:
        """Ask media for the files on the items, then on the connections."""
        found: list[SourceFile] = []
        async with self._stores.read() as repos:
            listing = ListAttachedFiles(repos, self._access)
            for target_type, ids in (
                (AttachmentTarget.NODE, item_ids),
                (AttachmentTarget.EDGE, connection_ids),
            ):
                files = await listing.handle(
                    ListAttachedFilesQuery(
                        target_type=target_type, target_ids=tuple(ids)
                    ),
                    self._actor,
                )
                found += [
                    SourceFile(
                        entity_id=attachment.target_id,
                        asset_id=asset.id,
                        filename=asset.filename,
                        content_type=asset.content_type,
                        size=asset.size,
                        sha256=asset.sha256,
                        cover=attachment.attribute_key is AttachmentKey.COVER,
                        field_key=attachment.field_key,
                        source_provider=asset.source_provider,
                        source_ref=asset.source_ref,
                    )
                    for attachment, asset in files
                ]
        return found

    async def open(
        self, file: SourceFile, *, remove_location: bool
    ) -> OpenedFile | None:
        """Copy the file while taking its checksum, then give the copy.

        What is stored is trusted over what was recorded, as the zip must agree with
        itself to be imported. A copy, so a change made meanwhile cannot come between
        the checksum and the bytes.
        """
        copy = SpooledTemporaryFile(max_size=_IN_MEMORY)  # noqa: SIM115 - `_drain` closes
        try:
            async for chunk in self._storage.retrieve(
                file.asset_id, MediaStatus.ATTACHED
            ):
                await asyncio.to_thread(copy.write, chunk)
            return await asyncio.to_thread(
                self._prepared, copy, file, remove_location=remove_location
            )
        except BaseException as error:
            copy.close()
            if isinstance(error, FileNotFoundError):
                return None
            raise

    def _prepared(
        self,
        copy: SpooledTemporaryFile[bytes],
        file: SourceFile,
        *,
        remove_location: bool,
    ) -> OpenedFile:
        """Take the position out if asked, and read off the size and checksum."""
        copy.seek(0)
        # By its bytes as well: a photo sent under the wrong type is kept as plain data.
        picture = file.content_type.startswith("image/") or filetype.is_image(
            copy.read(_SNIFFED)
        )
        if remove_location and picture:
            copy.seek(0)
            clean = self._images.remove_location(copy.read())
            if clean is not None:
                copy.seek(0)
                copy.write(clean)
        copy.seek(0)
        digest = hashlib.sha256()
        while chunk := copy.read(_CHUNK):
            digest.update(chunk)
        size = copy.tell()
        copy.seek(0)
        return OpenedFile(sha256=digest.hexdigest(), size=size, chunks=_drain(copy))


async def _drain(copy: SpooledTemporaryFile[bytes]) -> AsyncGenerator[bytes]:
    with copy:
        while chunk := await asyncio.to_thread(copy.read, _CHUNK):
            yield chunk


def build_media_pack_source(
    session_factory: async_sessionmaker[AsyncSession], actor: Actor
) -> MediaPackSource:
    """The source over the instance's own media storage."""
    return MediaPackSource(
        build_cover_stores(session_factory),
        actor,
        storage=LocalFilesystemMediaStorage(get_media_settings().storage_path),
    )


def get_media_pack_source(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaPackSource:
    """Provide the source for a request."""
    return build_media_pack_source(session_factory, actor)
