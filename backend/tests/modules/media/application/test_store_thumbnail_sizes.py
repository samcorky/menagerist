"""The larger thumbnails of a photo: as many as it is big enough for."""

import uuid

import pytest

from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.application.store_thumbnail_sizes import store_thumbnail_sizes
from app.modules.media.domain.media_asset import MediaStatus


@pytest.mark.parametrize(
    ("longest_side", "kept"),
    [
        (320, ()),
        (639, ()),
        (640, (640,)),
        (1279, (640,)),
        (1280, (640, 1280)),
        (4000, (640, 1280)),
    ],
)
async def test_a_photo_gets_each_size_it_is_big_enough_for(
    longest_side: int, kept: tuple[int, ...]
) -> None:
    """A thumbnail is never enlarged, so a small photo has none of the larger ones."""
    storage = InMemoryMediaStorage()
    asset_id = uuid.uuid7()

    sizes = await store_thumbnail_sizes(
        InMemoryImageProcessor(longest_side=longest_side),
        storage,
        asset_id,
        MediaStatus.STAGED,
        b"photo",
    )

    assert sizes == kept
    assert {key[2] for key in storage._larger} == set(kept)


async def test_a_photo_that_cannot_be_decoded_gets_none() -> None:
    """Nothing is stored when the processor cannot read the file."""
    storage = InMemoryMediaStorage()

    sizes = await store_thumbnail_sizes(
        InMemoryImageProcessor(generate_result=False),
        storage,
        uuid.uuid7(),
        MediaStatus.STAGED,
        b"photo",
    )

    assert sizes == ()
    assert not storage._larger
