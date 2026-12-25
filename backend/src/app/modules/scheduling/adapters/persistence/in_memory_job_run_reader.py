"""Read-side queries over in-memory scheduled work."""

from copy import copy
from typing import TYPE_CHECKING

from app.modules.scheduling.domain.job_run import RunStatus, RunTimes

if TYPE_CHECKING:
    from collections.abc import Collection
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

    async def recent_runs(
        self, job_keys: Collection[str], *, limit: int
    ) -> dict[str, list[JobRun]]:
        """Return each job's newest runs, with an empty list for one with none."""
        return {key: await self.history(key, limit=limit) for key in job_keys}

    async def run_times(self, job_keys: Collection[str]) -> dict[str, RunTimes]:
        """Sum up each job's runs, with nothing set for one with none."""
        return {key: self._times(key) for key in job_keys}

    def _times(self, job_key: str) -> RunTimes:
        runs = [run for run in self._store.runs.values() if run.job_key == job_key]
        return RunTimes(
            last_scheduled_for=max(
                (r.scheduled_for for r in runs if r.deduplication_key is not None),
                default=None,
            ),
            last_success=max(
                (
                    r.finished_at
                    for r in runs
                    if r.status is RunStatus.SUCCEEDED and r.finished_at is not None
                ),
                default=None,
            ),
            first_run=min((r.created_at for r in runs), default=None),
        )

    async def checked_until(self, job_keys: Collection[str]) -> datetime | None:
        """Return the furthest schedule cursor of these jobs."""
        return max(
            (
                cursor.checked_until
                for key, cursor in self._store.cursors.items()
                if key in job_keys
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
