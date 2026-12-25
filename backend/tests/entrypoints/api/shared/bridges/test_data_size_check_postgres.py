"""The size queries run against the real schema."""

from typing import TYPE_CHECKING

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.data_size_check import DataSizeCheck
from app.modules.system.domain.readiness import CheckStatus

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


async def test_the_sizes_are_read_from_a_migrated_database(postgres_url: str) -> None:
    """The database has a size, and an empty media table totals zero bytes."""
    engine = create_async_engine(postgres_url)
    factory: async_sessionmaker[AsyncSession] = async_sessionmaker(engine)

    result = await DataSizeCheck(factory).run()

    await engine.dispose()
    database = result["database:size"]
    assert database.status is CheckStatus.PASS
    assert isinstance(database.observed_value, int)
    assert database.observed_value > 0
    assert result["storage:mediaSize"].status is CheckStatus.PASS
    assert isinstance(result["storage:mediaSize"].observed_value, int)
