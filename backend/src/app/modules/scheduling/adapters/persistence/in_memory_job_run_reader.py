"""Read-side queries over in-memory scheduled work."""

from copy import copy
from typing import TYPE_CHECKING

from app.modules.scheduling.domain.job_run import RunStatus

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from app.modules.scheduling.adapters.persistence.in_memory_store import (
        InMemorySchedulingStore,
    )
    from app.modules.scheduling.domain.job_run import JobRun


class InMemoryJobRunReader:
    """Expose the same history and liveness queries as the durable store."""

    def __init__(self, store: InMemorySchedulingStore) -> None:
        self._store = store

    async def get(self, run_id: UUID) -> JobRun:
        """Return a run or raise UnknownRunError."""
        return self._store.get(run_id)

    async def active_run(self, job_key: str) -> JobRun | None:
        """Return running work first, otherwise the oldest queued run."""
        active = self._store.active(job_key)
        return active[0] if active else None

    async def history(self, job_key: str, *, limit: int) -> list[JobRun]:
        """Return recent runs for the requested job only."""
        rows = (run for run in self._store.runs.values() if run.job_key == job_key)
        recent = sorted(
            rows, key=lambda run: (run.created_at, run.id.int), reverse=True
        )[:limit]
        return [copy(run) for run in recent]

    async def last_scheduled_for(self, job_key: str) -> datetime | None:
        """Return the latest accepted scheduled fire, excluding manual work."""
        return max(
            (
                run.scheduled_for
                for run in self._store.runs.values()
                if run.job_key == job_key and run.deduplication_key is not None
            ),
            default=None,
        )

    async def last_success(self, job_key: str) -> datetime | None:
        """Return the latest finish of a successful run."""
        return max(
            (
                run.finished_at
                for run in self._store.runs.values()
                if run.job_key == job_key
                and run.status is RunStatus.SUCCEEDED
                and run.finished_at is not None
            ),
            default=None,
        )

    async def first_run(self, job_key: str) -> datetime | None:
        """Return the creation time of the oldest run kept."""
        return min(
            (
                run.created_at
                for run in self._store.runs.values()
                if run.job_key == job_key
            ),
            default=None,
        )

    async def worker_alive(
        self, since: datetime, *, worker_id: str | None = None
    ) -> bool:
        """Look at worker heartbeats rather than inferring liveness from jobs."""
        return any(
            moment >= since
            for identity, moment in self._store.workers.items()
            if worker_id is None or identity == worker_id
        )
