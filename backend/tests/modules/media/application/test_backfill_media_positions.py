"""Pictures stored before positions were kept are read once."""

from typing import TYPE_CHECKING

from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.application.backfill_media_positions import (
    BackfillMediaPositions,
    BackfillMediaPositionsCommand,
)
from app.modules.media.application.stage_media import StageMedia, StageMediaCommand
from app.modules.media.domain.media_asset import MediaStatus
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.domain.media_asset import MediaAsset


async def test_backfill_records_the_positions_of_attached_pictures() -> None:
    """Only pictures that say where they were taken, and have no position yet."""
    assets = InMemoryMediaAssetRepository()
    storage = InMemoryMediaStorage()
    uow = create_in_memory_media_uow(make_in_memory_repos(assets=assets))
    processor = InMemoryImageProcessor()
    guard = InMemoryAccessGuard()

    async def add(data: bytes, content_type: str = "image/jpeg") -> MediaAsset:
        async def chunks() -> AsyncIterator[bytes]:
            yield data

        asset = await StageMedia(uow, guard, storage, processor).handle(
            StageMediaCommand(
                filename="a.jpg",
                content_type=content_type,
                sniffed_content_type=content_type,
                stream=chunks(),
            ),
            SYSTEM_ACTOR,
        )
        asset.promote()
        await storage.move(asset.id, MediaStatus.STAGED, MediaStatus.ATTACHED)
        await assets.save(asset)
        return asset

    old = await add(b"pixels GPS")
    old.record_position(None)
    await assets.save(old)
    known = await add(b"pixels GPS")
    plain = await add(b"pixels")
    document = await add(b"GPS", "application/pdf")

    found = await BackfillMediaPositions(uow, guard, storage, processor).handle(
        BackfillMediaPositionsCommand(), SYSTEM_ACTOR
    )

    assert found == 1
    assert assets._assets[old.id].position == (51.5074, -0.1278)
    assert assets._assets[known.id].position == (51.5074, -0.1278)
    assert assets._assets[plain.id].position is None
    assert assets._assets[document.id].position is None
