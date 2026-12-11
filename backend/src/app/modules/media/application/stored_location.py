"""Take the location out of a stored original."""

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator

    from app.modules.media.domain.media_asset import MediaStatus
    from app.modules.media.ports.image_processor import ImageProcessorPort
    from app.modules.media.ports.media_storage import MediaStoragePort


async def _once(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def strip_stored_location(
    storage: MediaStoragePort,
    image_processor: ImageProcessorPort,
    asset_id: uuid.UUID,
    status: MediaStatus,
) -> tuple[bytes, int, str] | None:
    """Rewrite a stored picture without its location.

    Returns the bytes it held before, and its new size and hash, or None if it said
    nothing about where it was taken and was left as it was.
    """
    original = b"".join([c async for c in storage.retrieve(asset_id, status)])
    stripped = await asyncio.to_thread(image_processor.remove_location, original)
    if stripped is None:
        return None
    size, sha256 = await storage.store(asset_id, status, _once(stripped))
    return original, size, sha256


async def restore_original(
    storage: MediaStoragePort,
    asset_id: uuid.UUID,
    status: MediaStatus,
    original: bytes,
) -> None:
    """Put a picture back, for when the record of the change could not be saved."""
    await storage.store(asset_id, status, _once(original))
