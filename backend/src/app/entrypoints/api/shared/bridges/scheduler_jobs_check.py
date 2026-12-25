"""Bridge scheduled-job health into warn-only system readiness diagnostics."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.job_catalogue import (
    get_job_catalogue,
    get_schedule_source,
)
from app.modules.scheduling.adapters.persistence.job_run_reader import (
    SqlAlchemyJobRunReader,
)
from app.modules.scheduling.adapters.platform.cron_evaluator import (
    CronScheduleEvaluator,
)
from app.modules.scheduling.application.assess_job_health import (
    AssessJobHealth,
    AssessJobHealthQuery,
    JobHealth,
    LaneBacklog,
)
from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.platform.config import get_scheduler_settings
from app.platform.config.server import get_server_settings
from app.platform.database import DATABASE_OUTAGE_ERRORS
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.errors import MenageristError
from app.shared_kernel.jobs import HealthRule, Lane

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.scheduling.application.assess_job_health import AdvisedJob
    from app.modules.scheduling.domain.registry import JobRegistry
    from app.modules.scheduling.ports.schedule_evaluator import ScheduleEvaluator
    from app.modules.scheduling.ports.schedule_source import ScheduleSource

logger = structlog.get_logger(__name__)

OVERDUE_KEY = "scheduler:overdueJobs"
STUCK_KEY = "scheduler:stuckJobs"
FAILING_KEY = "scheduler:failingJobs"
STALE_KEY = "scheduler:staleJobs"
OTHER_KEY = "scheduler:otherWarnings"
QUEUE_KEYS = {
    Lane.DEFAULT: "scheduler:defaultQueue",
    Lane.HEAVY: "scheduler:heavyQueue",
}
ALL_KEYS = (
    OVERDUE_KEY,
    *QUEUE_KEYS.values(),
    STUCK_KEY,
    FAILING_KEY,
    STALE_KEY,
    OTHER_KEY,
)
# Where the rows point: the one page that lists the jobs (there is no per-job view yet).
SCHEDULED_TASKS_PATH = "/admin/scheduled-tasks"
# How long one of the modules' own rules may take.
_ADVICE_TIMEOUT = timedelta(seconds=3)


def _names(names: Sequence[str]) -> str:
    """Join job names for a sentence: `A`, `A and B`, `A, B and C`."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _duration(span: timedelta) -> str:
    minutes = max(1, round(span.total_seconds() / 60))
    hours, minutes = divmod(minutes, 60)
    if hours >= 48:
        return f"{round(hours / 24)} days"
    if hours and minutes:
        return f"{hours} h {minutes} min"
    return f"{hours} h" if hours else f"{minutes} min"


async def _ask(advised: Sequence[AdvisedJob]) -> list[str]:
    """Run the modules' own rules; one that breaks or hangs becomes a sentence too."""
    said: list[str] = []
    for item in advised:
        name = item.job.title or item.job.job_key
        for rule in item.job.advice:
            try:
                async with asyncio.timeout(_ADVICE_TIMEOUT.total_seconds()):
                    sentence = await rule(item.situation)
            except Exception as error:
                # A disk or database that is down is no bug, so it gets no traceback.
                if isinstance(
                    error, (*DATABASE_OUTAGE_ERRORS, OSError, MenageristError)
                ):
                    logger.warning(
                        "job advice failed",
                        job_key=item.job.job_key,
                        error=type(error).__name__,
                    )
                else:
                    logger.exception("job advice failed", job_key=item.job.job_key)
                sentence = f"A check for {name} could not run."
            if sentence:
                said.append(sentence)
    return said


def _backlog_output(backlog: LaneBacklog) -> str:
    reason = (
        f"behind {backlog.blocker}"
        if backlog.blocker
        else "and nothing is running in this queue"
    )
    return (
        f"{_names(backlog.waiting)} waiting {_duration(backlog.oldest_wait)}, {reason}."
    )


class SchedulerJobsCheck:
    """Warn about overdue, queued, stuck or failing jobs, including on check failure.

    Always reports one row per condition, never one per job, so the scheduler block
    stays the same size whether or not anything is wrong.
    """

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        *,
        registry: JobRegistry | None = None,
        schedules: ScheduleSource | None = None,
        evaluator: ScheduleEvaluator | None = None,
        public_origin: str | None = None,
        advice: bool = False,
    ) -> None:
        """Assess with the process's own jobs unless given others.

        `advice` also runs the modules' own rules, which only the administrators'
        report shows.
        """
        self._advice = advice
        self._public_origin = public_origin
        self._factory = factory
        self._registry = registry
        self._schedules = schedules
        self._evaluator = evaluator

    async def run(self) -> dict[str, CheckObservation]:
        """Assess job health in a short session; a failure only warns."""
        now = datetime.now(UTC)
        try:
            async with self._factory() as session:
                health = await AssessJobHealth(
                    SqlAlchemyJobRunReader(session),
                    get_access_guard(),
                    self._registry or get_job_catalogue().registry,
                    self._schedules or get_schedule_source(),
                    self._evaluator or CronScheduleEvaluator(),
                ).handle(
                    AssessJobHealthQuery(
                        now=now,
                        timezone=get_server_settings().time_zone.key,
                        disabled=frozenset(
                            HealthRule(rule)
                            for rule in get_scheduler_settings().disabled_health_rules
                        ),
                        advice=self._advice,
                    ),
                    SYSTEM_ACTOR,
                )
        except Exception as error:
            if isinstance(error, DATABASE_OUTAGE_ERRORS):
                logger.warning("job health check failed", error=type(error).__name__)
            else:
                logger.exception("job health check failed")
            return {
                key: CheckObservation(
                    component_type="component",
                    observed_value="unknown",
                    observed_unit="warnings" if key == OTHER_KEY else "jobs",
                    status=CheckStatus.WARN,
                    time=now,
                    output="Job health could not be checked.",
                )
                for key in ALL_KEYS
            }
        # The session is closed by now. The readiness checks share one connection, and a
        # module's rule may wait on a slow disk.
        advice = await _ask(health.advised)
        return self._observations(
            health,
            now,
            advice=advice,
            fail_allowed=get_scheduler_settings().fail_on_job_health,
        )

    def _observations(
        self,
        health: JobHealth,
        now: datetime,
        *,
        advice: list[str],
        fail_allowed: bool,
    ) -> dict[str, CheckObservation]:
        # The draft asks for absolute URIs, so with no public origin there is no link.
        links = (
            {"related": f"{self._public_origin}{SCHEDULED_TASKS_PATH}"}
            if self._public_origin
            else {}
        )

        def row(
            count: int,
            output: str | None,
            *,
            fails: bool = False,
            unit: str = "jobs",
        ) -> CheckObservation:
            # A failure only where a job asked for one and the operator allows it.
            problem = CheckStatus.FAIL if fails and fail_allowed else CheckStatus.WARN
            return CheckObservation(
                component_type="component",
                observed_value=count,
                observed_unit=unit,
                status=problem if count else CheckStatus.PASS,
                time=now,
                output=output if count else None,
                links=links if count else {},
            )

        rows = {
            OVERDUE_KEY: row(
                len(health.overdue),
                f"{_names(health.overdue)} did not start at the scheduled time.",
                fails=HealthRule.OVERDUE in health.escalated,
            ),
            STUCK_KEY: row(
                len(health.stuck),
                f"{_names(health.stuck)} running for longer than expected.",
                fails=HealthRule.STUCK in health.escalated,
            ),
            FAILING_KEY: row(
                len(health.failing),
                f"{_names(health.failing)} failed on recent runs.",
                fails=HealthRule.FAILING in health.escalated,
            ),
            STALE_KEY: row(
                len(health.stale),
                f"{_names(health.stale)} {'has' if len(health.stale) == 1 else 'have'}"
                + " not succeeded for longer than expected.",
                fails=HealthRule.STALE in health.escalated,
            ),
        }
        other = list(advice)
        if health.clock_ahead is not None:
            other.append(
                f"The scheduler is {_duration(health.clock_ahead)} ahead of this "
                + "server's clock. If a clock was wrong, scheduled jobs wait until the "
                + "time catches up."
            )
        rows[OTHER_KEY] = row(len(other), " ".join(other), unit="warnings")
        backlogs = {backlog.lane: backlog for backlog in health.backlogs}
        for lane, key in QUEUE_KEYS.items():
            backlog = backlogs.get(lane)
            rows[key] = row(
                len(backlog.waiting) if backlog else 0,
                _backlog_output(backlog) if backlog else None,
                fails=backlog.escalate if backlog else False,
            )
        return {key: rows[key] for key in ALL_KEYS}
