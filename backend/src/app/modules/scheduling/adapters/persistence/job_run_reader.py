"""Session-bound read-side queries for durable executions."""

from typing import TYPE_CHECKING

from sqlalchemy import String, case, cast, exists, func, select, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import aliased

from app.modules.scheduling.adapters.persistence.job_run_mapping import to_domain
from app.modules.scheduling.adapters.persistence.models import (
    JobRunModel,
    ScheduleCursorModel,
    WorkerHeartbeatModel,
)
from app.modules.scheduling.domain.errors import UnknownRunError
from app.modules.scheduling.domain.job_run import RunStatus, RunTimes

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.scheduling.domain.job_run import JobRun


class SqlAlchemyJobRunReader:
    """Return detached snapshots without committing the caller's session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, run_id: UUID) -> JobRun:
        """Return a run or raise the shared missing-run error."""
        model = await self._session.get(JobRunModel, run_id, populate_existing=True)
        if model is None:
            raise UnknownRunError(str(run_id))
        return to_domain(model)

    async def active_run(self, job_key: str) -> JobRun | None:
        """Prefer running work, otherwise the oldest queued occurrence."""
        model = await self._session.scalar(
            select(JobRunModel)
            .where(
                JobRunModel.job_key == job_key,
                JobRunModel.status.in_([RunStatus.RUNNING, RunStatus.QUEUED]),
            )
            .order_by(
                case((JobRunModel.status == RunStatus.RUNNING, 0), else_=1),
                JobRunModel.created_at,
                JobRunModel.id,
            )
            .limit(1)
            .execution_options(populate_existing=True)
        )
        return None if model is None else to_domain(model)

    async def history(self, job_key: str, *, limit: int) -> list[JobRun]:
        """Read recent runs in stable descending creation order."""
        models = await self._session.scalars(
            select(JobRunModel)
            .where(JobRunModel.job_key == job_key)
            .order_by(JobRunModel.created_at.desc(), JobRunModel.id.desc())
            .limit(limit)
            .execution_options(populate_existing=True)
        )
        return [to_domain(model) for model in models]

    async def recent_runs(
        self, job_keys: Collection[str], *, limit: int
    ) -> dict[str, list[JobRun]]:
        """Look each job up in the history index, rather than ranking every run."""
        wanted = (
            func.unnest(cast(list(set(job_keys)), ARRAY(String)))
            .table_valued("job_key")
            .render_derived(name="wanted")
        )
        newest = (
            select(JobRunModel)
            .where(JobRunModel.job_key == wanted.c.job_key)
            .order_by(JobRunModel.created_at.desc(), JobRunModel.id.desc())
            .limit(limit)
            .lateral("newest")
        )
        run = aliased(JobRunModel, newest)
        models = await self._session.scalars(
            select(run)
            .select_from(wanted)
            .join(newest, true())
            .order_by(run.created_at.desc(), run.id.desc())
            .execution_options(populate_existing=True)
        )
        recent: dict[str, list[JobRun]] = {key: [] for key in job_keys}
        for model in models:
            recent[model.job_key].append(to_domain(model))
        return recent

    async def run_times(self, job_keys: Collection[str]) -> dict[str, RunTimes]:
        """Leave manual runs out of the scheduled time, and failures of the success."""
        rows = await self._session.execute(
            select(
                JobRunModel.job_key,
                func.max(JobRunModel.scheduled_for).filter(
                    JobRunModel.deduplication_key.is_not(None)
                ),
                func.max(JobRunModel.finished_at).filter(
                    JobRunModel.status == RunStatus.SUCCEEDED
                ),
                func.min(JobRunModel.created_at),
            )
            .where(JobRunModel.job_key.in_(job_keys))
            .group_by(JobRunModel.job_key)
        )
        times = dict.fromkeys(job_keys, RunTimes())
        for job_key, scheduled, success, first in rows:
            times[job_key] = RunTimes(
                last_scheduled_for=scheduled, last_success=success, first_run=first
            )
        return times

    async def checked_until(self, job_keys: Collection[str]) -> datetime | None:
        """Leave out the cursors of jobs that no longer exist; nothing deletes them."""
        return await self._session.scalar(
            select(func.max(ScheduleCursorModel.checked_until)).where(
                ScheduleCursorModel.job_key.in_(job_keys)
            )
        )

    async def worker_alive(
        self, since: datetime, *, worker_id: str | None = None
    ) -> bool:
        """Check independent worker heartbeats, including idle workers."""
        condition = exists().where(WorkerHeartbeatModel.heartbeat_at >= since)
        if worker_id is not None:
            condition = condition.where(WorkerHeartbeatModel.worker_id == worker_id)
        return bool(await self._session.scalar(select(condition)))
