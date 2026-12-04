"""Runs held in a dict, for tests and a single process."""

from copy import deepcopy
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.enrichment_run import EnrichmentRunStatus

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.modules.enrichment.domain.enrichment_run import EnrichmentRun
    from app.shared_kernel.content_filter import ContentFilter

_WAITING = frozenset({EnrichmentRunStatus.QUEUED, EnrichmentRunStatus.RUNNING})


class InMemoryEnrichmentRunRepository:
    """`EnrichmentRunRepository` over copies, so a change needs saving."""

    def __init__(self) -> None:
        """Start empty."""
        self._runs: dict[uuid.UUID, EnrichmentRun] = {}

    async def add(self, run: EnrichmentRun) -> None:
        """Keep a new run."""
        self._runs[run.id] = deepcopy(run)

    async def get(
        self, run_id: uuid.UUID, *, scope: ContentFilter, for_update: bool = False
    ) -> EnrichmentRun | None:
        """Return a copy of the run, if in `scope`."""
        found = self._runs.get(run_id)
        if found is None or not scope.covers(found.owner_id):
            return None
        return deepcopy(found)

    async def save(self, run: EnrichmentRun) -> None:
        """Store a changed run."""
        self._runs[run.id] = deepcopy(run)

    async def list_for_owner(self, *, scope: ContentFilter) -> list[EnrichmentRun]:
        """Runs in `scope`, newest first."""
        found = [r for r in self._runs.values() if scope.covers(r.owner_id)]
        return deepcopy(sorted(found, key=lambda r: r.id, reverse=True))

    async def count_failed_since(self, since: datetime) -> int:
        """Runs that failed at or after `since`."""
        return sum(
            run.status is EnrichmentRunStatus.FAILED
            and run.finished_at is not None
            and run.finished_at >= since
            for run in self._runs.values()
        )

    async def list_waiting(self) -> list[EnrichmentRun]:
        """Queued and running runs, the longest untouched first."""
        waiting = [r for r in self._runs.values() if r.status in _WAITING]
        return deepcopy(sorted(waiting, key=lambda r: (r.updated_at, r.id)))
