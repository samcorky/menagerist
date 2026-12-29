from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.modules.system.adapters.persistence.models import ProcessMetricsModel
from app.modules.system.adapters.persistence.process_metrics_store import (
    SqlAlchemyProcessMetricsStore,
)
from app.modules.system.domain.metrics import RETIRED_PROCESS, ProcessSample, SampleKind

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
COUNTED = (
    ProcessSample(
        family="menagerist_outbound_requests",
        kind=SampleKind.COUNTER,
        help="Requests made to other services.",
        name="menagerist_outbound_requests_total",
        labels=(("service", "tmdb"), ("status_class", "2xx")),
        value=3.0,
    ),
    ProcessSample(
        family="menagerist_outbound_request_duration_seconds",
        kind=SampleKind.HISTOGRAM,
        help="Time until a request to another service finished.",
        name="menagerist_outbound_request_duration_seconds_bucket",
        labels=(("le", "0.25"), ("service", "tmdb")),
        value=2.0,
    ),
)


async def test_saved_counts_round_trip_and_a_save_replaces_them(
    db_session: AsyncSession,
) -> None:
    """Every field survives, and a process only ever has one row."""
    store = SqlAlchemyProcessMetricsStore(db_session)

    await store.save("web-a", COUNTED[:1], NOW - timedelta(minutes=1))
    await store.save("web-a", COUNTED, NOW)

    assert await store.written_since(NOW, also=RETIRED_PROCESS) == [COUNTED]


async def test_only_recent_processes_and_the_retired_one_are_read(
    db_session: AsyncSession,
) -> None:
    """A stale process is left out; the retired total counts however old."""
    store = SqlAlchemyProcessMetricsStore(db_session)
    await store.save("web-new", COUNTED, NOW)
    await store.save("web-old", COUNTED[:1], NOW - timedelta(hours=1))
    await store.save(RETIRED_PROCESS, COUNTED[1:], NOW - timedelta(days=9))

    read = await store.written_since(NOW - timedelta(minutes=10), also=RETIRED_PROCESS)

    assert read == [COUNTED[1:], COUNTED]


async def test_stale_processes_are_found_and_removed_but_the_kept_one_is_not(
    db_session: AsyncSession,
) -> None:
    """`written_before` names the stopped processes; `remove` forgets them."""
    store = SqlAlchemyProcessMetricsStore(db_session)
    await store.save("web-old", COUNTED, NOW - timedelta(hours=1))
    await store.save(RETIRED_PROCESS, COUNTED, NOW - timedelta(hours=2))
    await store.save("web-new", COUNTED, NOW)

    stale = await store.written_before(NOW, keep=RETIRED_PROCESS)
    await store.remove(stale)
    await store.remove([])

    assert stale == {"web-old": COUNTED}
    left = await store.written_since(NOW - timedelta(days=1), also=RETIRED_PROCESS)
    assert len(left) == 2


async def test_reading_an_absent_process_gives_nothing_and_a_row_to_lock(
    db_session: AsyncSession,
) -> None:
    """The retired entry is made empty on first use, so there is a row to lock."""
    store = SqlAlchemyProcessMetricsStore(db_session)

    assert await store.get(RETIRED_PROCESS) == ()
    await store.save(RETIRED_PROCESS, COUNTED, NOW)
    assert await store.get(RETIRED_PROCESS) == COUNTED


async def test_a_stale_process_another_transaction_holds_is_skipped(
    postgres_url: str,
) -> None:
    """Two processes folding stopped ones in at once never take the same one."""
    engine = create_async_engine(postgres_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as setup:
            await SqlAlchemyProcessMetricsStore(setup).save(
                "web-stale-lock", COUNTED, NOW - timedelta(hours=1)
            )
            await setup.commit()
        async with factory() as first, factory() as second:
            taken = await SqlAlchemyProcessMetricsStore(first).written_before(
                NOW, keep=RETIRED_PROCESS
            )
            seen = await SqlAlchemyProcessMetricsStore(second).written_before(
                NOW, keep=RETIRED_PROCESS
            )
            assert "web-stale-lock" in taken
            assert "web-stale-lock" not in seen
    finally:
        async with factory() as cleanup:
            await cleanup.execute(
                delete(ProcessMetricsModel).where(
                    ProcessMetricsModel.process_id == "web-stale-lock"
                )
            )
            await cleanup.commit()
        await engine.dispose()
