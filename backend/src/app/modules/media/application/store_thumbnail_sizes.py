"""Make and store the larger thumbnails of a photo."""

import asyncio
from typing import TYPE_CHECKING

from app.modules.media.domain.thumbnail_sizes import THUMBNAIL_SIZES

if TYPE_CHECKING:
    import uuid

    from app.modules.media.domain.media_asset import MediaStatus
    from app.modules.media.ports.image_processor import ImageProcessorPort
    from app.modules.media.ports.media_storage import MediaStoragePort


async def store_thumbnail_sizes(
    image_processor: ImageProcessorPort,
    storage: MediaStoragePort,
    asset_id: uuid.UUID,
    status: MediaStatus,
    data: bytes,
) -> tuple[int, ...]:
    """Store each larger thumbnail the photo is big enough for; return their sizes.

    A thumbnail is never enlarged, so the first size the photo is too small for ends
    the list: every larger one would be too big as well. The caller has already made
    the small thumbnail from `data`, so it is known to decode and not to be too large.
    """
    kept: list[int] = []
    for size in THUMBNAIL_SIZES:
        result = await asyncio.to_thread(
            image_processor.generate_thumbnail, data, max_dimension=size
        )
        if result is None or max(result.width, result.height) < size:
            break
        await storage.store_thumbnail(asset_id, status, result.data, size=size)
        kept.append(size)
    return tuple(kept)
