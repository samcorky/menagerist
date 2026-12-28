"""One contract for every run repository: in memory and Postgres."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import time_machine
from sqlalchemy import update

from app.modules.enrichment.adapters.persistence.enrichment_run_repository import (
    SqlAlchemyEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.models import EnrichmentRunModel
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    EnrichmentRunStatus,
    FillField,
    ItemResult,
    MadeLink,
    RunKind,
)
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.ports.enrichment_run_repository import (
        EnrichmentRunRepository,
    )

ME, YOU = uuid.uuid4(), uuid.uuid4()
A, B = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> EnrichmentRunRepository:
    """Each implementation, empty."""
    if request.param == "in_memory":
        return InMemoryEnrichmentRunRepository()
    session: AsyncSession = request.getfixturevalue("db_session")
    return SqlAlchemyEnrichmentRunRepository(session)


def _run(owner: uuid.UUID = ME, grants: frozenset[str] | None = None) -> EnrichmentRun:
    return EnrichmentRun.create(owner, RunKind.LINK, (A, B), grants=grants)


async def test_a_run_is_read_back_whole(repository: EnrichmentRunRepository) -> None:
    """Results, links and the token cap included."""
    run = _run(grants=frozenset({"enrichment:source:write"}))
    await repository.add(run)
    run.start(NOW)
    run.record(
        ItemResult(
            item_id=A,
            linked=(
                MadeLink(
                    link_id=uuid.uuid4(),
                    provider="books",
                    external_id="A1",
                    title="A",
                    made_at=NOW,
                ),
                MadeLink(
                    link_id=uuid.uuid4(), provider="films", external_id="F1", title="F"
                ),
            ),
            choose=("films",),
            failed=(("music", "Down."),),
        )
    )
    await repository.save(run)

    found = await repository.get(run.id, scope=ContentFilter.of(ME))

    assert found is not None
    assert (found.kind, found.status, found.item_ids, found.grants) == (
        RunKind.LINK,
        EnrichmentRunStatus.RUNNING,
        (A, B),
        frozenset({"enrichment:source:write"}),
    )
    assert found.results == run.results
    assert found.started_at == NOW


async def test_what_a_fill_would_write_is_read_back_in_its_shape(
    repository: EnrichmentRunRepository,
) -> None:
    """Titles and values, a place included, as they were found."""
    run = EnrichmentRun.create(ME, RunKind.FILL, (A,), grants=None)
    await repository.add(run)
    run.start(NOW)
    place = {"lat": 53.8, "lon": -1.55, "label": "Leeds"}
    run.record(
        ItemResult(
            item_id=A,
            fill=(
                FillField(key="birthplace", title="Birthplace", value=place),
                FillField(key="height", title="Height", value=1.93),
            ),
        )
    )
    await repository.save(run)

    found = await repository.get(run.id, scope=ContentFilter.of(ME))

    assert found is not None
    assert found.results == run.results


async def test_what_an_enrich_run_wrote_and_left_is_read_back(
    repository: EnrichmentRunRepository,
) -> None:
    """The fields written, those that differ, and an item left for having no link."""
    run = EnrichmentRun.create(ME, RunKind.ENRICH, (A, B), grants=None)
    await repository.add(run)
    run.start(NOW)
    run.record(ItemResult(item_id=A, written=("born",), differs=("name", "died")))
    run.record(ItemResult(item_id=B, unlinked=True))
    await repository.save(run)

    found = await repository.get(run.id, scope=ContentFilter.of(ME))

    assert found is not None
    assert found.kind is RunKind.ENRICH
    assert found.results == run.results
    assert (found.filled, found.to_review, found.unlinked) == (1, 1, 1)


@pytest.mark.integration
async def test_a_fill_kept_before_titles_reads_its_keys_as_titles(
    db_session: AsyncSession,
) -> None:
    """An older run held only the keys, and its page still opens."""
    repository = SqlAlchemyEnrichmentRunRepository(db_session)
    run = EnrichmentRun.create(ME, RunKind.FILL, (A,), grants=None)
    await repository.add(run)
    run.start(NOW)
    run.record(
        ItemResult(item_id=A, fill=(FillField(key="year", title="Year", value=1),))
    )
    await repository.save(run)
    await db_session.execute(
        update(EnrichmentRunModel)
        .where(EnrichmentRunModel.id == run.id)
        .values(results=[{**_stored(run), "fill": ["year"]}])
    )

    found = await repository.get(run.id, scope=ContentFilter.of(ME))

    assert found is not None
    assert found.results[0].fill == (FillField(key="year", title="year", value=None),)


def _stored(run: EnrichmentRun) -> dict[str, object]:
    return {
        "item_id": str(run.results[0].item_id),
        "linked": [],
        "choose": [],
        "failed": [],
        "written": [],
        "reviewed": False,
        "found": 0,
    }


async def test_a_run_is_only_read_within_scope(
    repository: EnrichmentRunRepository,
) -> None:
    """Another person's is not there."""
    run = _run()
    await repository.add(run)

    assert await repository.get(run.id, scope=ContentFilter.of(YOU)) is None
    assert await repository.get(uuid.uuid4(), scope=ContentFilter.everyone()) is None
    held = await repository.get(run.id, scope=ContentFilter.of(ME), for_update=True)
    assert held is not None


async def test_waiting_runs_come_longest_untouched_first(
    repository: EnrichmentRunRepository,
) -> None:
    """Paused and ended runs are not waiting."""
    with time_machine.travel(NOW, tick=False) as clock:
        first, second, paused = _run(), _run(YOU), _run()
        for run in (first, second, paused):
            await repository.add(run)
            clock.shift(timedelta(seconds=1))
        paused.pause()
        await repository.save(paused)
        first.start(datetime.now(UTC))
        await repository.save(first)

        waiting = await repository.list_waiting()

    assert [run.id for run in waiting] == [second.id, first.id]


async def test_a_persons_runs_are_listed_newest_first(
    repository: EnrichmentRunRepository,
) -> None:
    """Never anyone else's."""
    first, second, theirs = _run(), _run(), _run(YOU)
    for run in (first, second, theirs):
        await repository.add(run)

    listed = await repository.list_for_owner(scope=ContentFilter.of(ME))

    assert [run.id for run in listed] == [second.id, first.id]


async def test_runs_that_failed_since_a_moment_are_counted(
    repository: EnrichmentRunRepository,
) -> None:
    """Whoever they belong to; other endings are not failures."""
    old, recent, cancelled = _run(), _run(YOU), _run()
    old.fail("Then.", NOW - timedelta(days=2))
    recent.fail("Now.", NOW)
    cancelled.cancel(NOW)
    for run in (old, recent, cancelled):
        await repository.add(run)

    assert await repository.count_failed_since(NOW - timedelta(days=1)) == 1
