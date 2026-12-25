"""The size queries run against the real schema, and give up in time."""

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.data_size_check import DataSizeCheck
from app.modules.system.domain.readiness import CheckStatus

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(postgres_url: str) -> AsyncIterator[AsyncEngine]:
    """An engine on the migrated database."""
    engine = create_async_engine(postgres_url)
    yield engine
    await engine.dispose()


async def test_the_sizes_are_read_from_a_migrated_database(engine: AsyncEngine) -> None:
    """Both queries answer with a byte count."""
    result = await DataSizeCheck(async_sessionmaker(engine)).run()

    database = result["database:size"].observed_value
    originals = result["storage:originalFilesSize"].observed_value
    assert isinstance(database, int)
    assert database > 0
    assert isinstance(originals, int)
    assert originals >= 0


async def test_a_locked_table_warns_instead_of_hanging(engine: AsyncEngine) -> None:
    """A migration holding the media table costs its size only, not the report."""
    async with engine.connect() as migration, migration.begin():
        await migration.execute(
            text("LOCK TABLE media_assets IN ACCESS EXCLUSIVE MODE")
        )
        result = await DataSizeCheck(async_sessionmaker(engine), timeout_ms=100).run()

    assert result["storage:originalFilesSize"].status is CheckStatus.WARN
    assert result["database:size"].status is CheckStatus.PASS
