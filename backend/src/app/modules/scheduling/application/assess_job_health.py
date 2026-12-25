"""Find overdue, backlogged, stuck, failing and stale jobs for the status page."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, ClassVar

from app.modules.scheduling.domain.job_health import (
    JobFacts,
    is_failing,
    is_overdue,
    is_stale,
    is_stuck,
    longest_wait,
    runs_examined,
)
from app.modules.scheduling.domain.job_run import utc_instant
from app.modules.scheduling.ports.job_run_reader import JobRunReader
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.jobs import HealthRule, Lane

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.modules.scheduling.domain.registry import JobRegistry
    from app.modules.scheduling.ports.schedule_evaluator import ScheduleEvaluator
    from app.modules.scheduling.ports.schedule_source import ScheduleSource
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.jobs import JobDefinition

# How far back a missed occurrence is looked for. Older gaps are not reported.
_OVERDUE_LOOKBACK = timedelta(days=7)
# How far back the two latest fires are looked for to measure a schedule's interval.
_INTERVAL_LOOKBACK = timedelta(days=62)


@dataclass(frozen=True, kw_only=True)
class AssessJobHealthQuery:
    """The instant to assess, the instance timezone, and any rules switched off."""

    now: datetime
    timezone: str
    disabled: frozenset[HealthRule] = frozenset()


@dataclass(frozen=True, kw_only=True)
class LaneBacklog:
    """Runs in one lane that have waited longer than their job allows.

    Each lane has a single execution slot, so the blocker is whatever is running in
    that lane now, or nothing when no worker is consuming it.
    """

    lane: Lane
    waiting: tuple[str, ...]
    oldest_wait: timedelta
    blocker: str | None
    # Whether a job waiting here asks for its backlog to fail readiness, not warn.
    escalate: bool = False


@dataclass(frozen=True, kw_only=True)
class JobHealth:
    """Names of the jobs needing attention, per condition."""

    overdue: tuple[str, ...] = ()
    backlogs: tuple[LaneBacklog, ...] = ()
    stuck: tuple[str, ...] = ()
    failing: tuple[str, ...] = ()
    stale: tuple[str, ...] = ()
    # The rules where a job that has the problem asked for a failure, not a warning.
    escalated: frozenset[HealthRule] = frozenset()


@dataclass(frozen=True, kw_only=True)
class _Waiting:
    """A job whose oldest queued run has waited too long for its lane."""

    lane: Lane
    name: str
    wait: timedelta
    escalate: bool


# The rules that name a job. A backlog is judged per lane, so it is not one of them.
_RULES: dict[HealthRule, Callable[[JobFacts], bool]] = {
    HealthRule.OVERDUE: is_overdue,
    HealthRule.STUCK: is_stuck,
    HealthRule.FAILING: is_failing,
    HealthRule.STALE: is_stale,
}


def _backlogs(
    waiting: list[_Waiting], running: dict[Lane, str]
) -> tuple[LaneBacklog, ...]:
    """Group the waiting jobs by lane, with whatever is running there."""
    by_lane = {lane: [item for item in waiting if item.lane is lane] for lane in Lane}
    return tuple(
        LaneBacklog(
            lane=lane,
            waiting=tuple(item.name for item in items),
            oldest_wait=max(item.wait for item in items),
            blocker=running.get(lane),
            escalate=any(item.escalate for item in items),
        )
        for lane, items in by_lane.items()
        if items
    )


class AssessJobHealth(QueryHandler[JobRunReader, AssessJobHealthQuery, JobHealth]):
    """Judge each registered job against the thresholds on its own definition."""

    access: ClassVar[Access] = System()

    def __init__(
        self,
        repos: JobRunReader,
        guard: AccessGuard,
        registry: JobRegistry,
        schedules: ScheduleSource,
        evaluator: ScheduleEvaluator,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._schedules = schedules
        self._evaluator = evaluator

    async def _handle(self, request: AssessJobHealthQuery, actor: Actor) -> JobHealth:
        found: dict[HealthRule, list[str]] = {rule: [] for rule in HealthRule}
        escalated: set[HealthRule] = set()
        running: dict[Lane, str] = {}
        waiting: list[_Waiting] = []
        for facts in await self._facts(request):
            job = facts.job
            name = job.title or job.job_key
            if facts.in_flight:
                running[job.lane] = name
            for rule, applies in _RULES.items():
                if rule not in request.disabled and applies(facts):
                    found[rule].append(name)
                    if rule in job.fail_on:
                        escalated.add(rule)
            wait = longest_wait(facts)
            if wait is not None and HealthRule.BACKLOG not in request.disabled:
                waiting.append(
                    _Waiting(
                        lane=job.lane,
                        name=name,
                        wait=wait,
                        escalate=HealthRule.BACKLOG in job.fail_on,
                    )
                )
        return JobHealth(
            overdue=tuple(found[HealthRule.OVERDUE]),
            backlogs=_backlogs(waiting, running),
            stuck=tuple(dict.fromkeys(found[HealthRule.STUCK])),
            failing=tuple(found[HealthRule.FAILING]),
            stale=tuple(found[HealthRule.STALE]),
            escalated=frozenset(escalated),
        )

    async def _facts(self, request: AssessJobHealthQuery) -> list[JobFacts]:
        """Load what the rules need, with one read of each kind for all the jobs."""
        now = utc_instant(request.now)
        jobs = self._registry.all()
        keys = [job.job_key for job in jobs]
        schedules = await self._schedules.schedules_for(self._registry.schedule_keys())
        recent = await self._repos.recent_runs(
            keys, limit=max((runs_examined(job) for job in jobs), default=1)
        )
        times = await self._repos.run_times(keys)
        facts: list[JobFacts] = []
        for job in jobs:
            expression = schedules[job.schedule_key] if job.schedule_key else None
            facts.append(
                JobFacts(
                    job=job,
                    now=now,
                    # Every job was read to the longest window, so cut back to its own.
                    runs=tuple(recent[job.job_key][: runs_examined(job)]),
                    times=times[job.job_key],
                    # Cron is the slow part, so a switched-off rule skips it.
                    due=None
                    if HealthRule.OVERDUE in request.disabled
                    else await self._due(job, expression, now, request.timezone),
                    interval=None
                    if HealthRule.STALE in request.disabled
                    else await self._interval(job, expression, now, request.timezone),
                )
            )
        return facts

    async def _due(
        self, job: JobDefinition, expression: str | None, now: datetime, timezone: str
    ) -> datetime | None:
        """The latest occurrence that should have started, with time to spare."""
        if not expression:
            return None
        cutoff = now - (job.max_lateness + job.overdue_grace)
        return await self._evaluator.latest_fire(
            expression, timezone, after=cutoff - _OVERDUE_LOOKBACK, until=cutoff
        )

    async def _interval(
        self, job: JobDefinition, expression: str | None, now: datetime, timezone: str
    ) -> timedelta | None:
        """The gap between the two latest occurrences of the schedule in force now."""
        if not expression or job.stale_after_intervals is None:
            return None
        latest = await self._evaluator.latest_fire(
            expression, timezone, after=now - _INTERVAL_LOOKBACK, until=now
        )
        if latest is None:
            return None
        before = await self._evaluator.latest_fire(
            expression,
            timezone,
            after=latest - _INTERVAL_LOOKBACK,
            until=latest - timedelta(microseconds=1),
        )
        return None if before is None else latest - before
