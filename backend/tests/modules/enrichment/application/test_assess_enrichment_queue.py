"""How the enrichment queue is doing: waiting, stuck and failed runs, counted."""

import uuid
from datetime import UTC, datetime, timedelta

import time_machine

from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.application.assess_enrichment_queue import (
    AssessEnrichmentQueue,
    AssessEnrichmentQueueQuery,
    QueueHealth,
)
from app.modules.enrichment.domain.enrichment_run import EnrichmentRun, RunKind
from app.shared_kernel.access import System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def _run() -> EnrichmentRun:
    return EnrichmentRun.create(
        uuid.uuid4(), RunKind.LINK, (uuid.uuid4(),), grants=None
    )


async def _assess(repository: InMemoryEnrichmentRunRepository) -> QueueHealth:
    use_case = AssessEnrichmentQueue(repository, InMemoryAccessGuard())
    return await use_case.handle(AssessEnrichmentQueueQuery(), SYSTEM_ACTOR)


def test_it_is_the_systems_to_ask() -> None:
    """It counts everyone's runs."""
    assert AssessEnrichmentQueue.access == System()


async def test_an_empty_queue_has_nothing_to_report() -> None:
    """Every count is nought."""
    assert await _assess(InMemoryEnrichmentRunRepository()) == QueueHealth()


async def test_waiting_stalled_and_recently_failed_runs_are_counted() -> None:
    """Paused and finished runs are neither waiting nor trouble."""
    repository = InMemoryEnrichmentRunRepository()
    with time_machine.travel(NOW - timedelta(days=3), tick=False) as clock:
        old_failure = _run()
        old_failure.fail("Long ago.", datetime.now(UTC))
        clock.move_to(NOW - timedelta(hours=2))
        stuck = _run()
        clock.move_to(NOW)
        fresh, paused, failed = _run(), _run(), _run()
        paused.pause()
        failed.fail("No longer allowed.", NOW)
        for run in (old_failure, stuck, fresh, paused, failed):
            await repository.add(run)

        health = await _assess(repository)

    assert health == QueueHealth(waiting=2, stalled=1, failed_recently=1)
