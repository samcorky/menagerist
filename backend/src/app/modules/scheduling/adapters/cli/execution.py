"""Invoke registered handlers with guards and independent execution recording."""

import asyncio
import inspect
import time
from annotationlib import Format
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog

from app.entrypoints.api.shared.progress import make_reporter
from app.modules.scheduling.adapters.cli.job_progress import JobRunProgressSink
from app.modules.scheduling.application.check_job_execution import (
    CheckJobExecutionQuery,
)
from app.modules.scheduling.application.finish_job_run import FinishJobRunCommand
from app.modules.scheduling.application.get_job_next_run import GetJobNextRunQuery
from app.modules.scheduling.application.heartbeat_job_run import HeartbeatJobRunCommand
from app.modules.scheduling.domain.errors import LostClaimError, UnknownRunError
from app.modules.scheduling.domain.job_run import RunStatus
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.progress import NULL_PROGRESS, failure_reason

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from app.modules.scheduling.application.check_job_execution import CheckJobExecution
    from app.modules.scheduling.application.finish_job_run import FinishJobRun
    from app.modules.scheduling.application.get_job_next_run import GetJobNextRun
    from app.modules.scheduling.application.heartbeat_job_run import HeartbeatJobRun
    from app.modules.scheduling.application.record_job_run_progress import (
        RecordJobRunProgress,
    )
    from app.modules.scheduling.domain.job_run import JobRun
    from app.modules.scheduling.ports.restore_guard import RestoreGuard
    from app.shared_kernel.jobs import JobDefinition, JobHandler, JobResult
    from app.shared_kernel.progress import ProgressReporter


logger = structlog.get_logger(__name__)


def accepts_arguments(handler: JobHandler) -> bool:
    """Whether the handler declares an `arguments` parameter to receive its inputs."""
    # Annotations stay strings: a handler may import its types only for type checking.
    signature = inspect.signature(handler, annotation_format=Format.STRING)
    return "arguments" in signature.parameters


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _elapsed(started: float) -> float:
    return round(time.monotonic() - started, 3)


class JobExecutor:
    """Own handler tasks and resource lifetimes at the worker boundary."""

    def __init__(
        self,
        heartbeat: Callable[[], HeartbeatJobRun],
        finish: Callable[[], FinishJobRun],
        eligibility: CheckJobExecution,
        restore: RestoreGuard,
        *,
        now: Callable[[], datetime] = _utc_now,
        heartbeat_interval: float = 30,
        next_run: Callable[[], GetJobNextRun] | None = None,
        timezone: str = "UTC",
        record_progress: Callable[[], RecordJobRunProgress] | None = None,
    ) -> None:
        self._heartbeat_factory = heartbeat
        self._finish_factory = finish
        self._eligibility = eligibility
        self._restore = restore
        self._now = now
        self._heartbeat_interval = heartbeat_interval
        self._next_run = next_run
        self._timezone = timezone
        self._record_progress = record_progress

    async def execute(
        self, run: JobRun, job: JobDefinition, handler: JobHandler
    ) -> None:
        """Execute owned work, leaving cancelled or lost work for the reaper."""
        if run.worker_id is None:
            raise LostClaimError("An unclaimed job cannot execute")
        worker_id = run.worker_id
        with structlog.contextvars.bound_contextvars(
            job_key=run.job_key,
            run_id=str(run.id),
            lane=job.lane.value,
            worker_id=worker_id,
        ):
            started = time.monotonic()
            logger.info("job started")
            try:
                status, error = await self._record(run, worker_id, job, handler)
            except asyncio.CancelledError:
                logger.warning("job cancelled", duration_seconds=_elapsed(started))
                raise
            except LostClaimError, UnknownRunError:
                logger.warning("job claim lost", duration_seconds=_elapsed(started))
                raise
            next_run_at = await self._next_run_at(job)
            if status is RunStatus.SKIPPED:
                logger.info(
                    "job skipped",
                    reason=error,
                    duration_seconds=_elapsed(started),
                    next_run_at=next_run_at,
                )
            else:
                log = logger.info if status is RunStatus.SUCCEEDED else logger.warning
                log(
                    "job finished",
                    status=status.value,
                    duration_seconds=_elapsed(started),
                    next_run_at=next_run_at,
                )

    async def _next_run_at(self, job: JobDefinition) -> str | None:
        """Describe the next fire without letting a lookup hide a recorded result."""
        if self._next_run is None:
            return None
        try:
            upcoming = await self._next_run().handle(
                GetJobNextRunQuery(
                    job_key=job.job_key, now=self._now(), timezone=self._timezone
                ),
                SYSTEM_ACTOR,
            )
        except Exception:
            logger.warning("next scheduled run could not be determined", exc_info=True)
            return None
        return upcoming.isoformat() if upcoming else None

    async def _record(
        self, run: JobRun, worker_id: str, job: JobDefinition, handler: JobHandler
    ) -> tuple[RunStatus, str | None]:
        run_id = run.id
        await self._heartbeat(run_id, worker_id)
        async with self._restore.try_hold() as acquired:
            reason = await self._eligibility.handle(
                CheckJobExecutionQuery(job=job, restore_available=acquired),
                SYSTEM_ACTOR,
            )
            if reason is not None:
                await self._finish(run_id, worker_id, RunStatus.SKIPPED, reason)
                return RunStatus.SKIPPED, reason
            arguments = job.arguments_with_defaults(run.arguments)
            status, error, result = await self._run_with_heartbeats(
                run_id, worker_id, handler, arguments
            )
            await self._finish(run_id, worker_id, status, error, result)
            return status, error

    async def _heartbeat(self, run_id: UUID, worker_id: str) -> None:
        await self._heartbeat_factory().handle(
            HeartbeatJobRunCommand(run_id=run_id, worker_id=worker_id, now=self._now()),
            SYSTEM_ACTOR,
        )

    async def _finish(
        self,
        run_id: UUID,
        worker_id: str,
        status: RunStatus,
        error: str | None,
        result: JobResult | None = None,
    ) -> None:
        await self._finish_factory().handle(
            FinishJobRunCommand(
                run_id=run_id,
                worker_id=worker_id,
                status=status,
                now=self._now(),
                error=error,
                result=result,
            ),
            SYSTEM_ACTOR,
        )

    def _reporter(self, run_id: UUID, worker_id: str) -> ProgressReporter:
        """Report to the run's row, or to nobody when no recorder is wired."""
        if self._record_progress is None:
            return NULL_PROGRESS
        return make_reporter(
            JobRunProgressSink(self._record_progress, run_id, worker_id)
        )

    async def _invoke(
        self,
        run_id: UUID,
        worker_id: str,
        handler: JobHandler,
        arguments: dict[str, Any],
    ) -> tuple[RunStatus, str | None, JobResult | None]:
        reporter = self._reporter(run_id, worker_id)
        try:
            # Only a handler that declares `arguments` is given them.
            result = await (
                handler(SYSTEM_ACTOR, reporter, arguments=arguments)
                if accepts_arguments(handler)
                else handler(SYSTEM_ACTOR, reporter)
            )
        except Exception as exc:
            logger.exception("scheduled job failed", run_id=run_id)
            # The row keeps where the job stopped; the reporter owner records it.
            await reporter.fail(failure_reason(exc))
            return RunStatus.FAILED, repr(exc), None
        return RunStatus.SUCCEEDED, None, result

    async def _heartbeat_loop(self, run_id: UUID, worker_id: str) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            await self._heartbeat(run_id, worker_id)

    async def _run_with_heartbeats(
        self,
        run_id: UUID,
        worker_id: str,
        handler: JobHandler,
        arguments: dict[str, Any],
    ) -> tuple[RunStatus, str | None, JobResult | None]:
        execution = asyncio.create_task(
            self._invoke(run_id, worker_id, handler, arguments)
        )
        heartbeat = asyncio.create_task(self._heartbeat_loop(run_id, worker_id))
        try:
            done, _ = await asyncio.wait(
                {execution, heartbeat}, return_when=asyncio.FIRST_COMPLETED
            )
            if heartbeat in done:
                await heartbeat
            return await execution
        finally:
            execution.cancel()
            heartbeat.cancel()
            await asyncio.gather(execution, heartbeat, return_exceptions=True)
