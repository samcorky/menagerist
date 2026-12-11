"""Where a picture was taken is passed on from its upload, kept or not."""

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
from app.modules.media.application.stage_media import StageMedia, StageMediaCommand
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


async def _picture(data: bytes) -> AsyncIterator[bytes]:
    yield data


@pytest.mark.parametrize(
    ("data", "remove", "expected"),
    [
        (b"a picture GPS", False, (51.5074, -0.1278)),
        (b"a picture GPS", True, (51.5074, -0.1278)),
        (b"a picture", False, None),
    ],
)
async def test_the_position_is_offered_whether_or_not_it_is_kept(
    data: bytes, remove: bool, expected: tuple[float, float] | None
) -> None:
    """Taking it out of the file does not stop it being offered for the item."""
    uow = create_in_memory_media_uow(
        make_in_memory_repos(assets=InMemoryMediaAssetRepository())
    )
    stage = StageMedia(
        uow, InMemoryAccessGuard(), InMemoryMediaStorage(), InMemoryImageProcessor()
    )

    asset = await stage.handle(
        StageMediaCommand(
            filename="p.jpg",
            content_type="image/jpeg",
            sniffed_content_type="image/jpeg",
            stream=_picture(data),
            remove_location=remove,
        ),
        SYSTEM_ACTOR,
    )

    assert asset.taken_at == expected
