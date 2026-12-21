import asyncio
import hashlib
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.store_thumbnail_sizes import store_thumbnail_sizes
from app.modules.media.application.stored_location import strip_stored_location
from app.modules.media.domain.content_type_safety import (
    guessed_type_matches,
    resolve_trusted_content_type,
)
from app.modules.media.domain.errors import ImageTooLargeError
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.modules.media.domain.thumbnail_eligibility import is_thumbnailable_image
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.log_safe import loggable

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.ports.image_processor import ImageProcessorPort
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger(__name__)

_MAX_THUMBNAILABLE_SIZE = 25 * 1024 * 1024  # skip thumbnailing above this, not an error


@dataclass(kw_only=True)
class StageMediaCommand:
    """Request to stage a new media upload."""

    filename: str
    content_type: str
    stream: "AsyncIterator[bytes]"
    sniffed_content_type: str | None = field(default=None)
    max_size: int | None = field(default=None)
    source_provider: str | None = field(default=None)
    source_ref: str | None = field(default=None)
    # Take where a picture was taken out of the file before it is kept.
    remove_location: bool = field(default=False)


class StageMedia(CommandHandler[MediaUnitOfWork, StageMediaCommand, MediaAsset]):
    """Stream an upload to staging storage and record it in the database."""

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: MediaUnitOfWork,
        guard: AccessGuard,
        storage: MediaStoragePort,
        image_processor: ImageProcessorPort,
    ) -> None:
        super().__init__(uow, guard)
        self._storage = storage
        self._image_processor = image_processor

    async def _handle(self, command: StageMediaCommand, actor: Actor) -> MediaAsset:
        """Write the stream to staged storage, then persist the asset record.

        The id is pre-generated so the storage adapter knows the destination path
        before the DB row is written.
        """
        asset_id = uuid.uuid7()

        if not guessed_type_matches(command.filename, command.content_type):
            logger.warning(
                "media content-type does not match filename extension",
                asset_id=str(asset_id),
                filename=loggable(command.filename),
                declared_content_type=command.content_type,
            )

        trusted_content_type = resolve_trusted_content_type(
            command.content_type, command.sniffed_content_type
        )
        if trusted_content_type != command.content_type:
            logger.warning(
                "media content-type downgraded: unconfirmed by signature",
                asset_id=str(asset_id),
                filename=loggable(command.filename),
                declared_content_type=command.content_type,
                sniffed_content_type=command.sniffed_content_type,
            )

        size, sha256 = await self._storage.store(
            asset_id,
            MediaStatus.STAGED,
            command.stream,
            max_size=command.max_size,
        )

        taken_at: tuple[float, float] | None = None
        stripping = command.remove_location and trusted_content_type.startswith(
            "image/"
        )
        if stripping:
            size, sha256, taken_at = await self._strip(asset_id, size, sha256)

        asset = MediaAsset.create(
            asset_id=asset_id,
            owner_id=actor.id,
            filename=command.filename,
            content_type=trusted_content_type,
            size=size,
            sha256=sha256,
            source_provider=command.source_provider,
            source_ref=command.source_ref,
        )
        asset.taken_at = taken_at

        if (
            is_thumbnailable_image(trusted_content_type)
            and size <= _MAX_THUMBNAILABLE_SIZE
        ):
            thumbnail_data = b"".join(
                [
                    chunk
                    async for chunk in self._storage.retrieve(
                        asset_id, MediaStatus.STAGED
                    )
                ]
            )
            await self._note_position(asset, thumbnail_data, stripping=stripping)
            try:
                result = await asyncio.to_thread(
                    self._image_processor.generate_thumbnail, thumbnail_data
                )
            except ImageTooLargeError:
                await self._storage.delete(asset_id, MediaStatus.STAGED)
                raise
            if result:
                await self._storage.store_thumbnail(
                    asset_id, MediaStatus.STAGED, result.data
                )
                asset.mark_thumbnail_generated(
                    sha256=hashlib.sha256(result.data).hexdigest(),
                    width=result.width,
                    height=result.height,
                    sizes=await store_thumbnail_sizes(
                        self._image_processor,
                        self._storage,
                        asset_id,
                        MediaStatus.STAGED,
                        thumbnail_data,
                    ),
                )

        async with self._uow as repos:
            await repos.assets.add(asset)
            await self._uow.commit()
        logger.info(
            "media staged", asset_id=asset.id, filename=loggable(command.filename)
        )
        return asset

    async def _note_position(
        self, asset: MediaAsset, data: bytes, *, stripping: bool
    ) -> None:
        """Note where the file says it was taken, to offer and, if kept, to record."""
        if asset.taken_at is None:
            asset.taken_at = await self._read_location(data)
            # A stripped file says nowhere, so nothing is recorded for it.
            if not stripping:
                asset.position = asset.taken_at

    async def _read_location(self, data: bytes) -> tuple[float, float] | None:
        return await asyncio.to_thread(self._image_processor.read_location, data)

    async def _strip(
        self, asset_id: uuid.UUID, size: int, sha256: str
    ) -> tuple[int, str, tuple[float, float] | None]:
        """Take the position out of the staged file.

        It is read before it goes, so it can still be offered for the item.
        """
        stripped = await strip_stored_location(
            self._storage, self._image_processor, asset_id, MediaStatus.STAGED
        )
        if stripped is None:
            return size, sha256, None
        original, size, sha256 = stripped
        return size, sha256, await self._read_location(original)
