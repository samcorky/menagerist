"""A picture's location: read from the file, kept beside it, removed from both."""

import hashlib
import uuid
from typing import TYPE_CHECKING

import pytest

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
from app.modules.media.application.get_media_location import (
    GetMediaLocation,
    GetMediaLocationQuery,
)
from app.modules.media.application.remove_media_location import (
    RemoveMediaLocation,
    RemoveMediaLocationCommand,
)
from app.modules.media.application.stage_media import StageMedia, StageMediaCommand
from app.modules.media.domain.errors import MediaAssetNotFoundError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.domain.media_asset import MediaAsset

TAKEN_SOMEWHERE = b"pixels GPS pixels"


class World:
    """One person's media, in memory."""

    def __init__(self) -> None:
        self.assets = InMemoryMediaAssetRepository()
        self.storage = InMemoryMediaStorage()
        self.repos = make_in_memory_repos(assets=self.assets)
        self.uow = create_in_memory_media_uow(self.repos)
        self.processor = InMemoryImageProcessor()
        self.guard = InMemoryAccessGuard()

    async def upload(
        self,
        data: bytes,
        content_type: str = "image/jpeg",
        *,
        remove_location: bool = False,
    ) -> MediaAsset:
        """Stage a file as an upload would."""

        async def chunks() -> AsyncIterator[bytes]:
            yield data

        return await StageMedia(
            self.uow, self.guard, self.storage, self.processor
        ).handle(
            StageMediaCommand(
                filename="a.jpg" if content_type == "image/jpeg" else "a.pdf",
                content_type=content_type,
                sniffed_content_type=content_type,
                stream=chunks(),
                remove_location=remove_location,
            ),
            SYSTEM_ACTOR,
        )

    async def stored(self, asset: MediaAsset) -> bytes:
        """The bytes now on file."""
        return b"".join(
            [c async for c in self.storage.retrieve(asset.id, asset.status)]
        )

    async def where(self, asset_id: uuid.UUID) -> tuple[float, float] | None:
        """Ask where the picture was taken."""
        return await GetMediaLocation(
            self.repos, self.guard, self.storage, self.processor
        ).handle(GetMediaLocationQuery(asset_id=asset_id), SYSTEM_ACTOR)

    async def remove(self, asset_id: uuid.UUID) -> None:
        """Remove the picture's location."""
        await RemoveMediaLocation(
            self.uow, self.guard, self.storage, self.processor
        ).handle(RemoveMediaLocationCommand(asset_id=asset_id), SYSTEM_ACTOR)


def _describes(asset: MediaAsset, data: bytes) -> bool:
    return (asset.size, asset.sha256) == (len(data), hashlib.sha256(data).hexdigest())


async def test_an_upload_keeps_its_location_unless_asked() -> None:
    """The file is stored as it arrived."""
    world = World()

    asset = await world.upload(TAKEN_SOMEWHERE)

    assert await world.stored(asset) == TAKEN_SOMEWHERE
    assert await world.where(asset.id) == (51.5074, -0.1278)


async def test_an_upload_can_drop_its_location_before_it_is_kept() -> None:
    """The record describes the file as stored, not as sent."""
    world = World()

    asset = await world.upload(TAKEN_SOMEWHERE, remove_location=True)

    stored = await world.stored(asset)
    assert b"GPS" not in stored
    assert _describes(asset, stored)
    assert await world.where(asset.id) is None


@pytest.mark.parametrize(
    ("data", "content_type"),
    [(b"pixels only", "image/jpeg"), (TAKEN_SOMEWHERE, "application/pdf")],
)
async def test_only_pictures_with_a_location_are_rewritten(
    data: bytes, content_type: str
) -> None:
    """Anything else is left byte for byte."""
    world = World()

    asset = await world.upload(data, content_type, remove_location=True)
    await world.remove(asset.id)

    assert await world.stored(asset) == data
    assert _describes(asset, data)


async def test_a_document_has_no_location() -> None:
    """Only pictures are read."""
    world = World()
    asset = await world.upload(TAKEN_SOMEWHERE, "application/pdf")

    assert await world.where(asset.id) is None


async def test_a_stored_location_can_be_removed() -> None:
    """File and record change together."""
    world = World()
    asset = await world.upload(TAKEN_SOMEWHERE)

    await world.remove(asset.id)

    stored = await world.stored(asset)
    saved = world.assets._assets[asset.id]
    assert b"GPS" not in stored
    assert _describes(saved, stored)


async def test_a_failed_save_puts_the_file_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A record must never describe a file that is no longer there."""
    world = World()
    asset = await world.upload(TAKEN_SOMEWHERE)

    async def refuse(_: MediaAsset) -> None:
        raise RuntimeError

    monkeypatch.setattr(world.assets, "save", refuse)

    with pytest.raises(RuntimeError):
        await world.remove(asset.id)

    assert await world.stored(asset) == TAKEN_SOMEWHERE


async def test_an_unknown_picture_is_not_found() -> None:
    """For reading and removing alike."""
    world = World()

    with pytest.raises(MediaAssetNotFoundError):
        await world.where(uuid.uuid7())
    with pytest.raises(MediaAssetNotFoundError):
        await world.remove(uuid.uuid7())


async def test_an_upload_records_the_position_it_keeps() -> None:
    """What the file says is what the record holds."""
    world = World()

    kept = await world.upload(TAKEN_SOMEWHERE)
    stripped = await world.upload(TAKEN_SOMEWHERE, remove_location=True)
    nowhere = await world.upload(b"pixels only")

    assert kept.position == (51.5074, -0.1278)
    assert stripped.position is None
    assert nowhere.position is None


async def test_removing_a_location_forgets_the_position() -> None:
    """The record never claims a place the file no longer says."""
    world = World()
    asset = await world.upload(TAKEN_SOMEWHERE)

    await world.remove(asset.id)

    assert world.assets._assets[asset.id].position is None


async def test_removing_forgets_a_position_the_file_no_longer_has() -> None:
    """A record that fell out of step with its file is put right."""
    world = World()
    asset = await world.upload(b"pixels only")
    asset.record_position((1.0, 2.0))

    await world.remove(asset.id)

    assert world.assets._assets[asset.id].position is None
