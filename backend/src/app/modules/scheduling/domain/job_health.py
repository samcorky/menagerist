"""The rules a job's health is judged by, kept free of storage and clocks.

Each rule reads only a job's `JobFacts`, which `AssessJobHealth` loads for every job at
once, so adding a rule adds no database read.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.modules.scheduling.domain.job_run import JobRun, RunStatus, RunTimes
from app.shared_kernel.jobs import JobDefinition

# Recent runs examined per job; enough for a streak plus runs with no outcome.
_HISTORY_FLOOR = 10
_FAILED = {RunStatus.FAILED, RunStatus.ABANDONED}
# Skipped runs say nothing about health and in-flight ones have no outcome yet.
_NO_OUTCOME = {RunStatus.SKIPPED, RunStatus.QUEUED, RunStatus.RUNNING}


def runs_examined(job: JobDefinition) -> int:
    """How many of the job's newest runs its rules look at."""
    return max(_HISTORY_FLOOR, job.failure_streak * 2)


@dataclass(frozen=True, slots=True, kw_only=True)
class JobFacts:
    """What is known about one job at the moment it is judged."""

    job: JobDefinition
    now: datetime
    # The cron expression in force, or None while the schedule is off.
    schedule: str | None = None
    # Its newest runs, newest first: `runs_examined` of them at most.
    runs: tuple[JobRun, ...] = ()
    times: RunTimes = field(default_factory=RunTimes)
    # The latest occurrence that should have started by now; None without a schedule.
    due: datetime | None = None
    # The gap between the schedule's two latest occurrences.
    interval: timedelta | None = None

    @property
    def in_flight(self) -> tuple[JobRun, ...]:
        """The runs in progress."""
        return tuple(run for run in self.runs if run.status is RunStatus.RUNNING)


def is_overdue(facts: JobFacts) -> bool:
    """An occurrence was due, with time to spare, but never submitted.

    A job with no scheduled run yet is not flagged: a fresh install looks the same as a
    scheduler fault, and the worker heartbeat covers a dead worker.
    """
    submitted = facts.times.last_scheduled_for
    return facts.due is not None and submitted is not None and submitted < facts.due


def longest_wait(facts: JobFacts) -> timedelta | None:
    """How long the oldest queued run has waited, if longer than the job allows."""
    allowed = facts.job.max_lateness + facts.job.overdue_grace
    late = [
        facts.now - run.scheduled_for
        for run in facts.runs
        if run.status is RunStatus.QUEUED and run.scheduled_for <= facts.now - allowed
    ]
    return max(late, default=None)


def is_stuck(facts: JobFacts) -> bool:
    """A run has been in progress for longer than the job's `stuck_after`."""
    return any(
        run.started_at is not None
        and facts.now - run.started_at > facts.job.stuck_after
        for run in facts.in_flight
    )


def is_failing(facts: JobFacts) -> bool:
    """The newest `failure_streak` outcomes are all failures."""
    outcomes = [run for run in facts.runs if run.status not in _NO_OUTCOME]
    streak = outcomes[: facts.job.failure_streak]
    return len(streak) == facts.job.failure_streak and all(
        run.status in _FAILED for run in streak
    )


def is_stale(facts: JobFacts) -> bool:
    """No success for more than `stale_after_intervals` of the job's own schedule.

    A job with its schedule off, or none, has no interval to measure and is left alone.
    One that has never succeeded counts from its first run, and one that has never run
    at all is not stale: a fresh install looks the same as a fault.
    """
    intervals = facts.job.stale_after_intervals
    since = facts.times.last_success or facts.times.first_run
    if intervals is None or facts.interval is None or since is None:
        return False
    return facts.now - since > facts.interval * intervals
