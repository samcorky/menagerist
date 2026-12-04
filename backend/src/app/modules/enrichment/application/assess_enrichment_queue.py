"""How the enrichment queue is doing, as counts alone."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, ClassVar, Final

from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.ports.enrichment_run_repository import (
        EnrichmentRunRepository,
    )
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

# A waiting run is worked in turns of a minute, so one untouched this long is stuck.
STALLED_AFTER: Final = timedelta(hours=1)
_RECENT: Final = timedelta(days=1)


@dataclass(kw_only=True)
class AssessEnrichmentQueueQuery:
    """Request for how the queue is doing."""


@dataclass(frozen=True, kw_only=True)
class QueueHealth:
    """Counts across everyone's runs; nothing about whose or what."""

    waiting: int = 0
    stalled: int = 0
    failed_recently: int = 0


class AssessEnrichmentQueue(UseCase[AssessEnrichmentQueueQuery, QueueHealth]):
    """Count the runs waiting, those stuck waiting and those that failed lately."""

    access: ClassVar[Access] = System()

    def __init__(self, runs: EnrichmentRunRepository, guard: AccessGuard) -> None:
        """Initialise with the runs."""
        self._guard = guard
        self._runs = runs

    async def _handle(
        self, request: AssessEnrichmentQueueQuery, actor: Actor
    ) -> QueueHealth:
        """Read the counts."""
        now = datetime.now(UTC)
        waiting = await self._runs.list_waiting()
        return QueueHealth(
            waiting=len(waiting),
            stalled=sum(run.updated_at <= now - STALLED_AFTER for run in waiting),
            failed_recently=await self._runs.count_failed_since(now - _RECENT),
        )
