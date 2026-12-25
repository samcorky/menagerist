"""Overdue, stuck and repeatedly failing jobs are found from run history."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.scheduling.adapters.persistence.in_memory_job_run_reader import (
    InMemoryJobRunReader,
)
from app.modules.scheduling.adapters.persistence.in_memory_store import (
    InMemorySchedulingStore,
)
from app.modules.scheduling.adapters.platform.in_memory_schedule_evaluator import (
    InMemoryScheduleEvaluator,
)
from app.modules.scheduling.adapters.platform.in_memory_schedule_source import (
    InMemoryScheduleSource,
)
from app.modules.scheduling.application.assess_job_health import (
    AssessJobHealth,
    AssessJobHealthQuery,
    JobHealth,
)
from app.modules.scheduling.domain.job_run import JobRun, RunStatus
from app.modules.scheduling.domain.registry import JobRegistry
from app.modules.scheduling.domain.schedule_cursor import ScheduleCursor
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.jobs import HealthRule, JobDefinition, JobSituation, Lane

NOW = datetime(2026, 10, 27, 12, tzinfo=UTC)
# max_lateness (10 min) plus the default grace (5 min).
DUE_BY = NOW - timedelta(minutes=15)
FIRE = datetime(2026, 10, 27, 3, tzinfo=UTC)

BACKUP = JobDefinition(job_key="backup", schedule_key="backup.cron", title="Backup")
PURGE = JobDefinition(job_key="purge", schedule_key="purge.cron")
# Daily at 03:00, so two intervals is 48 hours.
DAILY_BACKUP = JobDefinition(
    job_key="backup",
    schedule_key="backup.cron",
    title="Backup",
    stale_after_intervals=2,
)
FIRES = [FIRE - timedelta(days=1), FIRE]
MANUAL = JobDefinition(job_key="manual")


class Fixture:
    """An in-memory scheduler with a daily 03:00 job, plus helpers to seed runs."""

    def __init__(
        self,
        *definitions: JobDefinition,
        fires: list[datetime] | None = None,
    ) -> None:
        self.store = InMemorySchedulingStore()
        self.use_case = AssessJobHealth(
            InMemoryJobRunReader(self.store),
            get_access_guard(),
            JobRegistry(definitions or (BACKUP,)),
            InMemoryScheduleSource({"backup.cron": "0 3 * * *", "purge.cron": ""}),
            InMemoryScheduleEvaluator({"0 3 * * *": fires or [FIRE]}),
        )

    def add(
        self,
        job_key: str = "backup",
        *,
        status: RunStatus = RunStatus.SUCCEEDED,
        scheduled_for: datetime = FIRE,
        age: timedelta = timedelta(hours=1),
        scheduled: bool = True,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> JobRun:
        """Store a run created `age` before NOW."""
        run = JobRun.create(
            job_key=job_key,
            scheduled_for=scheduled_for,
            deduplication_key=uuid7() if scheduled else None,
        )
        run.created_at = NOW - age
        run.status = status
        run.started_at = started_at
        run.finished_at = finished_at
        self.store.save(run)
        return run

    def look_until(self, moment: datetime) -> None:
        """Pretend the scheduler has already looked for due jobs up to `moment`."""
        self.store.cursors["backup"] = ScheduleCursor(
            job_key="backup", expression=None, timezone="UTC", checked_until=moment
        )

    async def assess(self, *disabled: HealthRule) -> JobHealth:
        """Assess every registered job at NOW, with some rules switched off."""
        return await self.use_case.handle(
            AssessJobHealthQuery(now=NOW, timezone="UTC", disabled=frozenset(disabled)),
            SYSTEM_ACTOR,
        )


async def test_healthy_jobs_report_nothing() -> None:
    """A job that ran at its last fire is not flagged."""
    fixture = Fixture()
    fixture.add()
    assert await fixture.assess() == JobHealth()


async def test_queued_run_past_its_window_is_a_lane_backlog() -> None:
    """Work waiting longer than lateness plus grace is queue pressure, not overdue."""
    fixture = Fixture()
    fixture.add(status=RunStatus.QUEUED, scheduled_for=DUE_BY)
    health = await fixture.assess()
    assert health.overdue == ()
    (backlog,) = health.backlogs
    assert backlog.lane is Lane.DEFAULT
    assert backlog.waiting == ("Backup",)
    assert backlog.oldest_wait == timedelta(minutes=15)
    assert backlog.blocker is None


async def test_queued_run_inside_its_window_is_not_a_backlog() -> None:
    """Work that is merely waiting its turn is fine."""
    fixture = Fixture()
    fixture.add(status=RunStatus.QUEUED, scheduled_for=DUE_BY + timedelta(seconds=1))
    assert (await fixture.assess()).backlogs == ()


async def test_backlog_names_what_is_holding_the_lane() -> None:
    """A lane has one slot, so the running job in it is the blocker."""
    heavy = JobDefinition(job_key="big", lane=Lane.HEAVY, title="Big job")
    waiting = JobDefinition(job_key="late", lane=Lane.HEAVY, title="Late job")
    other = JobDefinition(job_key="quick", title="Quick")
    fixture = Fixture(heavy, waiting, other)
    fixture.add("big", status=RunStatus.RUNNING, started_at=NOW, age=timedelta(hours=3))
    fixture.add("late", status=RunStatus.QUEUED, scheduled_for=NOW - timedelta(hours=3))
    fixture.add("quick", status=RunStatus.RUNNING, started_at=NOW)
    (backlog,) = (await fixture.assess()).backlogs
    assert backlog.lane is Lane.HEAVY
    assert backlog.waiting == ("Late job",)
    assert backlog.oldest_wait == timedelta(hours=3)
    assert backlog.blocker == "Big job"


async def test_backlog_behind_the_same_job_is_found() -> None:
    """A queued run hidden behind a running run of its own job still counts."""
    fixture = Fixture()
    fixture.add(status=RunStatus.RUNNING, age=timedelta(minutes=30), started_at=NOW)
    fixture.add(status=RunStatus.QUEUED, scheduled_for=DUE_BY, age=timedelta(hours=2))
    (backlog,) = (await fixture.assess()).backlogs
    assert backlog.blocker == "Backup"


async def test_each_lane_with_a_backlog_is_reported_separately() -> None:
    """Default and heavy lanes are independent capacity."""
    fixture = Fixture(
        JobDefinition(job_key="a"), JobDefinition(job_key="b", lane=Lane.HEAVY)
    )
    fixture.add("a", status=RunStatus.QUEUED, scheduled_for=DUE_BY)
    fixture.add("b", status=RunStatus.QUEUED, scheduled_for=DUE_BY)
    lanes = [backlog.lane for backlog in (await fixture.assess()).backlogs]
    assert lanes == [Lane.DEFAULT, Lane.HEAVY]


async def test_missed_occurrence_is_overdue() -> None:
    """The scheduler never submitted the latest fire that was due."""
    fixture = Fixture()
    fixture.add(scheduled_for=FIRE - timedelta(days=1))
    assert (await fixture.assess()).overdue == ("Backup",)


async def test_manual_runs_do_not_hide_a_missed_occurrence() -> None:
    """Only scheduled submissions count towards the watermark."""
    fixture = Fixture()
    fixture.add(scheduled_for=FIRE - timedelta(days=1))
    fixture.add(scheduled_for=FIRE, scheduled=False)
    assert (await fixture.assess()).overdue == ("Backup",)


async def test_fire_inside_the_window_is_not_yet_overdue() -> None:
    """A fire younger than lateness plus grace gets time to be submitted."""
    fixture = Fixture(fires=[NOW - timedelta(minutes=14)])
    fixture.add(scheduled_for=FIRE - timedelta(days=1))
    assert (await fixture.assess()).overdue == ()


async def test_job_that_never_ran_is_not_flagged_overdue() -> None:
    """A fresh install cannot be told apart from a scheduler fault."""
    assert (await Fixture().assess()).overdue == ()


@pytest.mark.parametrize("definition", [PURGE, MANUAL])
async def test_unscheduled_or_switched_off_jobs_are_never_overdue(
    definition: JobDefinition,
) -> None:
    """Without an expression there is nothing to be late for."""
    fixture = Fixture(definition)
    fixture.add(definition.job_key, scheduled_for=FIRE - timedelta(days=3))
    assert (await fixture.assess()).overdue == ()


async def test_running_past_the_threshold_is_stuck() -> None:
    """The threshold comes from the job definition."""
    fixture = Fixture()
    fixture.add(
        status=RunStatus.RUNNING, started_at=NOW - timedelta(hours=1, seconds=1)
    )
    assert (await fixture.assess()).stuck == ("Backup",)


async def test_running_within_the_threshold_is_not_stuck() -> None:
    """A long but normal run is left alone."""
    fixture = Fixture()
    fixture.add(status=RunStatus.RUNNING, started_at=NOW - timedelta(hours=1))
    assert (await fixture.assess()).stuck == ()


async def test_a_job_may_declare_a_longer_stuck_threshold() -> None:
    """Heavy jobs override the default."""
    slow = JobDefinition(job_key="slow", stuck_after=timedelta(hours=6))
    fixture = Fixture(slow)
    fixture.add("slow", status=RunStatus.RUNNING, started_at=NOW - timedelta(hours=5))
    assert (await fixture.assess()).stuck == ()


async def test_consecutive_failures_are_flagged() -> None:
    """Three failed or abandoned runs in a row make a failing job."""
    fixture = Fixture()
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=1))
    fixture.add(status=RunStatus.ABANDONED, age=timedelta(hours=2))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=3))
    assert (await fixture.assess()).failing == ("Backup",)


async def test_a_success_breaks_the_streak() -> None:
    """Only an unbroken run of failures counts."""
    fixture = Fixture()
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=1))
    fixture.add(status=RunStatus.SUCCEEDED, age=timedelta(hours=2))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=3))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=4))
    assert (await fixture.assess()).failing == ()


async def test_too_few_runs_are_not_a_streak() -> None:
    """Two failures do not reach the default streak of three."""
    fixture = Fixture()
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=1))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=2))
    assert (await fixture.assess()).failing == ()


async def test_skipped_and_in_flight_runs_are_ignored_for_failures() -> None:
    """A skipped run or the current attempt neither extends nor breaks a streak."""
    fixture = Fixture(JobDefinition(job_key="backup", failure_streak=2))
    fixture.add(status=RunStatus.RUNNING, age=timedelta(minutes=5), started_at=NOW)
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=1))
    fixture.add(status=RunStatus.SKIPPED, age=timedelta(hours=2))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=3))
    assert (await fixture.assess()).failing == ("backup",)


async def test_each_condition_lists_every_affected_job_by_name() -> None:
    """Titles are preferred and the job key is the fallback."""
    fixture = Fixture(BACKUP, JobDefinition(job_key="plain"), MANUAL)
    for key in ("backup", "plain"):
        for hours in (1, 2, 3):
            fixture.add(key, status=RunStatus.FAILED, age=timedelta(hours=hours))
    assert (await fixture.assess()).failing == ("Backup", "plain")


async def test_only_the_system_actor_may_ask() -> None:
    """The readiness boundary owns this query."""
    with pytest.raises(ForbiddenError):
        await Fixture().use_case.handle(
            AssessJobHealthQuery(now=NOW, timezone="UTC"), Actor(id=uuid7())
        )


async def test_no_success_within_the_window_is_stale() -> None:
    """Two daily intervals pass without a success."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    fixture.add(finished_at=NOW - timedelta(hours=49))
    assert (await fixture.assess()).stale == ("Backup",)


async def test_a_recent_success_is_not_stale() -> None:
    """A success inside the window, even with failures since, is not stale."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    fixture.add(finished_at=NOW - timedelta(hours=30))
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=2))
    assert (await fixture.assess()).stale == ()


async def test_a_manual_success_counts() -> None:
    """A backup started by hand is a backup."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    fixture.add(finished_at=NOW - timedelta(days=5))
    fixture.add(scheduled=False, finished_at=NOW - timedelta(hours=3))
    assert (await fixture.assess()).stale == ()


async def test_never_succeeded_counts_from_the_first_run() -> None:
    """A job that only ever failed is stale once its first run is old enough."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=5))
    assert (await fixture.assess()).stale == ()
    fixture.add(status=RunStatus.FAILED, age=timedelta(hours=50))
    assert (await fixture.assess()).stale == ("Backup",)


async def test_a_job_that_never_ran_is_not_stale() -> None:
    """Nothing to judge on a fresh install."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    assert (await fixture.assess()).stale == ()


async def test_a_job_with_no_stale_threshold_is_never_stale() -> None:
    """The threshold is opt-in."""
    fixture = Fixture(BACKUP, fires=FIRES)
    fixture.add(finished_at=NOW - timedelta(days=30))
    assert (await fixture.assess()).stale == ()


@pytest.mark.parametrize("definition", [PURGE, MANUAL])
async def test_unscheduled_or_switched_off_jobs_are_never_stale(
    definition: JobDefinition,
) -> None:
    """Without a schedule in force there is no interval to measure."""
    fixture = Fixture(replace(definition, stale_after_intervals=2), fires=FIRES)
    month_ago = NOW - timedelta(days=30)
    fixture.add(definition.job_key, finished_at=month_ago)
    assert (await fixture.assess()).stale == ()


async def test_a_schedule_with_one_fire_has_no_interval() -> None:
    """Fewer than two fires in the lookback leaves nothing to compare."""
    fixture = Fixture(DAILY_BACKUP, fires=[FIRE])
    fixture.add(finished_at=NOW - timedelta(days=30))
    assert (await fixture.assess()).stale == ()


async def test_a_schedule_with_no_fire_in_the_lookback_is_left_alone() -> None:
    """A schedule that has not fired for months has no latest fire to measure from."""
    fixture = Fixture(DAILY_BACKUP, fires=[FIRE - timedelta(days=200)])
    fixture.add(finished_at=NOW - timedelta(days=30))
    assert (await fixture.assess()).stale == ()


async def test_a_switched_off_rule_reports_nothing() -> None:
    """Each rule can be disabled on its own and the others carry on."""
    fixture = Fixture(DAILY_BACKUP, fires=FIRES)
    fixture.add(finished_at=NOW - timedelta(days=5))
    fixture.add(
        status=RunStatus.RUNNING,
        started_at=NOW - timedelta(hours=3),
        age=timedelta(hours=3),
    )
    health = await fixture.assess()
    assert health.stale == ("Backup",)
    assert health.stuck == ("Backup",)
    health = await fixture.assess(HealthRule.STALE)
    assert health.stale == ()
    assert health.stuck == ("Backup",)
    assert (await fixture.assess(HealthRule.STUCK)).stuck == ()


async def test_overdue_failing_and_backlog_can_be_switched_off() -> None:
    """The remaining rules honour the same list."""
    fixture = Fixture(BACKUP, fires=FIRES)
    for _ in range(3):
        fixture.add(status=RunStatus.FAILED, scheduled_for=FIRE - timedelta(days=3))
    fixture.add(status=RunStatus.QUEUED, scheduled_for=DUE_BY, scheduled=False)
    before = await fixture.assess()
    assert before.failing == ("Backup",)
    assert before.overdue == ("Backup",)
    assert before.backlogs
    after = await fixture.assess(
        HealthRule.FAILING, HealthRule.OVERDUE, HealthRule.BACKLOG
    )
    assert after == JobHealth()


async def test_a_job_asks_to_fail_only_for_the_rules_it_names() -> None:
    """A problem on a job that opted in is escalated; one that did not is not."""
    strict = JobDefinition(
        job_key="strict",
        title="Strict",
        fail_on=frozenset({HealthRule.STUCK, HealthRule.FAILING, HealthRule.OVERDUE}),
    )
    lax = JobDefinition(job_key="lax", title="Lax")
    fixture = Fixture(strict, lax)
    fixture.add("strict", status=RunStatus.RUNNING, started_at=NOW - timedelta(hours=2))
    fixture.add("lax", status=RunStatus.RUNNING, started_at=NOW - timedelta(hours=2))

    health = await fixture.assess()

    assert health.stuck == ("Strict", "Lax")
    assert health.escalated == {HealthRule.STUCK}


async def test_nothing_is_escalated_when_no_job_has_the_problem() -> None:
    """Opting in changes nothing while the job is healthy."""
    job = JobDefinition(
        job_key="backup",
        title="Backup",
        fail_on=frozenset(HealthRule) - {HealthRule.OTHER},
    )
    fixture = Fixture(job)
    fixture.add()

    assert (await fixture.assess()).escalated == frozenset()


async def test_failing_stale_overdue_and_backlog_can_each_be_escalated() -> None:
    """Every rule has its own way of asking."""
    every = frozenset(HealthRule) - {HealthRule.OTHER}
    failing = Fixture(JobDefinition(job_key="backup", title="B", fail_on=every))
    for hours in (1, 2, 3):
        failing.add(status=RunStatus.FAILED, age=timedelta(hours=hours))
    failing.add(status=RunStatus.QUEUED, scheduled_for=DUE_BY)
    stale = Fixture(
        JobDefinition(
            job_key="backup",
            schedule_key="backup.cron",
            title="B",
            stale_after_intervals=2,
            fail_on=every,
        ),
        fires=FIRES,
    )
    stale.add(finished_at=NOW - timedelta(hours=49))
    overdue = Fixture(
        JobDefinition(
            job_key="backup", schedule_key="backup.cron", title="B", fail_on=every
        )
    )
    overdue.add(scheduled_for=FIRE - timedelta(days=1))

    failed = await failing.assess()

    assert HealthRule.FAILING in failed.escalated
    assert [b.escalate for b in failed.backlogs] == [True]
    assert HealthRule.STALE in (await stale.assess()).escalated
    assert HealthRule.OVERDUE in (await overdue.assess()).escalated


async def test_each_job_is_judged_on_its_own_number_of_runs() -> None:
    """Another job's longer streak does not bring older runs of this one into view."""
    fixture = Fixture(BACKUP, JobDefinition(job_key="long", failure_streak=20))
    fixture.add(
        status=RunStatus.RUNNING,
        age=timedelta(days=3),
        started_at=NOW - timedelta(days=3),
    )
    for hours in range(1, 11):
        fixture.add(age=timedelta(hours=hours))
    assert (await fixture.assess()).stuck == ()


async def test_no_registered_jobs_is_healthy() -> None:
    """An empty catalogue has nothing to judge."""
    fixture = Fixture()
    fixture.use_case = AssessJobHealth(
        InMemoryJobRunReader(fixture.store),
        get_access_guard(),
        JobRegistry(()),
        InMemoryScheduleSource({}),
        InMemoryScheduleEvaluator({}),
    )
    assert await fixture.assess() == JobHealth()


async def _fine(_situation: JobSituation) -> str | None:
    return None


async def _worried(situation: JobSituation) -> str | None:
    return f"Schedule {situation.schedule}, last success {situation.last_success}."


async def _broken(_situation: JobSituation) -> str | None:
    raise RuntimeError("no such folder")


async def _advise(fixture: Fixture, *disabled: HealthRule) -> JobHealth:
    return await fixture.use_case.handle(
        AssessJobHealthQuery(
            now=NOW, timezone="UTC", disabled=frozenset(disabled), advice=True
        ),
        SYSTEM_ACTOR,
    )


async def test_a_modules_own_rule_adds_its_sentence() -> None:
    """A rule is told the schedule and the last success, and may say nothing."""
    job = JobDefinition(
        job_key="backup", schedule_key="backup.cron", advice=(_fine, _worried)
    )
    fixture = Fixture(job)
    fixture.add(finished_at=NOW)
    assert (await _advise(fixture)).advice == (
        f"Schedule 0 3 * * *, last success {NOW}.",
    )


async def test_a_rule_that_breaks_is_reported_and_stops_nothing() -> None:
    """The other rules still speak, and the error itself stays in the log."""
    fixture = Fixture(
        JobDefinition(job_key="a", title="Tidy up", advice=(_broken,)),
        JobDefinition(job_key="b", advice=(_worried,)),
    )
    assert (await _advise(fixture)).advice == (
        "A check for Tidy up could not run.",
        "Schedule None, last success None.",
    )


async def test_modules_rules_run_only_when_asked_for_and_not_switched_off() -> None:
    """The public probe does not ask, and an operator can turn them off."""
    fixture = Fixture(JobDefinition(job_key="a", advice=(_worried,)))
    fixture.look_until(NOW + timedelta(days=1))
    assert await fixture.assess() == JobHealth()
    assert await _advise(fixture, HealthRule.OTHER) == JobHealth()


@pytest.mark.parametrize(
    ("ahead", "expected"),
    [
        (timedelta(minutes=-1), None),
        (timedelta(minutes=5), None),
        (timedelta(hours=2), timedelta(hours=2)),
    ],
)
async def test_a_scheduler_ahead_of_the_clock_is_reported(
    ahead: timedelta, expected: timedelta | None
) -> None:
    """A little skew between worker and server is fine; hours keep jobs from running."""
    fixture = Fixture()
    fixture.look_until(NOW + ahead)
    assert (await _advise(fixture)).clock_ahead == expected


async def test_a_scheduler_that_never_ticked_is_not_ahead() -> None:
    """A fresh install has no position yet."""
    assert (await _advise(Fixture())).clock_ahead is None
