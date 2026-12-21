import asyncio
import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.store_thumbnail_sizes import store_thumbnail_sizes
from app.modules.media.domain.errors import ImageTooLargeError
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.thumbnail_eligibility import is_thumbnailable_image
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.media.ports.image_processor import ImageProcessorPort
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

_MAX_THUMBNAILABLE_SIZE = 25 * 1024 * 1024


@dataclass(kw_only=True)
class RegenerateThumbnailsCommand:
    """Request to regenerate thumbnails for all attached, thumbnailable assets."""

    max_dimension: int = 320


class RegenerateThumbnails(
    CommandHandler[MediaUnitOfWork, RegenerateThumbnailsCommand, int]
):
    """Re-generate and re-store thumbnails for already-attached media assets.

    A backfill for assets uploaded before a thumbnailing improvement (e.g. an
    EXIF-orientation or encoder-quality fix) shipped, so their thumbnails can
    catch up without re-uploading the original file.
    """

    access: ClassVar[Access] = System()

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

    async def _handle(self, command: RegenerateThumbnailsCommand, actor: Actor) -> int:
        """Regenerate thumbnails for eligible attached assets; return the count done."""
        async with self._uow as repos:
            assets = await repos.assets.list_by_status(
                status=MediaStatus.ATTACHED, scope=ContentFilter.everyone()
            )

        count = 0
        for asset in assets:
            if not is_thumbnailable_image(asset.content_type):
                continue
            if asset.size > _MAX_THUMBNAILABLE_SIZE:
                continue

            data = b"".join(
                [
                    chunk
                    async for chunk in self._storage.retrieve(asset.id, asset.status)
                ]
            )
            try:
                result = await asyncio.to_thread(
                    self._image_processor.generate_thumbnail,
                    data,
                    max_dimension=command.max_dimension,
                )
            except ImageTooLargeError:
                logger.warning("image too large to thumbnail", asset_id=asset.id)
                continue
            if result is None:
                continue

            await self._storage.store_thumbnail(asset.id, asset.status, result.data)
            asset.mark_thumbnail_generated(
                sha256=hashlib.sha256(result.data).hexdigest(),
                width=result.width,
                height=result.height,
                sizes=await store_thumbnail_sizes(
                    self._image_processor,
                    self._storage,
                    asset.id,
                    asset.status,
                    data,
                ),
            )
            async with self._uow as repos:
                await repos.assets.save(asset)
                await self._uow.commit()
            count += 1
        logger.info("thumbnails regenerated", count=count)
        return count
