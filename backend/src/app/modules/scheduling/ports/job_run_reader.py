"""JobRunReader driven port for durable scheduled work."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime
    from uuid import UUID

    from app.modules.scheduling.domain.job_run import JobRun, RunTimes


class JobRunReader(Protocol):
    """Engine-independent operations on job-run data."""

    async def get(self, run_id: UUID) -> JobRun:
        """Return a run or raise UnknownRunError."""
        ...

    async def active_run(self, job_key: str) -> JobRun | None:
        """Return running work first, otherwise the oldest waiting run."""
        ...

    async def history(self, job_key: str, *, limit: int) -> list[JobRun]:
        """Return recent runs of one job, newest first."""
        ...

    async def recent_runs(
        self, job_keys: Collection[str], *, limit: int
    ) -> dict[str, list[JobRun]]:
        """Return the `limit` newest runs of each job, newest first, in one read."""
        ...

    async def run_times(self, job_keys: Collection[str]) -> dict[str, RunTimes]:
        """Return the times that sum up each job's kept runs, in one read."""
        ...

    async def checked_until(self, job_keys: Collection[str]) -> datetime | None:
        """Return the latest moment the scheduler has looked up to for these jobs."""
        ...

    async def worker_alive(
        self, since: datetime, *, worker_id: str | None = None
    ) -> bool:
        """Check a specific worker, or any worker, for liveness since the cutoff."""
        ...
