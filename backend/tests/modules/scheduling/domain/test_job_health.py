"""The stale rule counts in the job's own schedule intervals."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.scheduling.domain.job_health import JobFacts, is_stale, runs_examined
from app.modules.scheduling.domain.job_run import RunTimes
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.jobs import HealthRule, JobDefinition

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
DAY = timedelta(days=1)


def _stale(
    *, success: timedelta | None, first: timedelta | None, intervals: int = 2
) -> bool:
    return is_stale(
        JobFacts(
            job=JobDefinition(job_key="x", stale_after_intervals=intervals),
            now=NOW,
            times=RunTimes(
                last_success=None if success is None else NOW - success,
                first_run=None if first is None else NOW - first,
            ),
            interval=DAY,
        )
    )


@pytest.mark.parametrize(
    ("success", "expected"),
    [
        (timedelta(hours=32), False),
        (timedelta(hours=48), False),
        (timedelta(hours=48, seconds=1), True),
        (timedelta(days=3), True),
    ],
)
def test_a_success_older_than_the_window_is_stale(
    success: timedelta, *, expected: bool
) -> None:
    """Exactly the window is still fine; one second more is not."""
    assert _stale(success=success, first=timedelta(days=90)) is expected


def test_a_longer_interval_widens_the_window() -> None:
    """The same age is fine for a job that runs less often."""
    weekly = is_stale(
        JobFacts(
            job=JobDefinition(job_key="x", stale_after_intervals=2),
            now=NOW,
            times=RunTimes(
                last_success=NOW - timedelta(days=3),
                first_run=NOW - timedelta(days=90),
            ),
            interval=7 * DAY,
        )
    )
    assert weekly is False


@pytest.mark.parametrize(
    ("first", "expected"),
    [(timedelta(hours=5), False), (timedelta(hours=49), True)],
)
def test_a_job_that_never_succeeded_counts_from_its_first_run(
    first: timedelta, *, expected: bool
) -> None:
    """A fresh job gets the same time to succeed as any other."""
    assert _stale(success=None, first=first) is expected


def test_a_job_that_never_ran_is_not_stale() -> None:
    """A fresh install looks the same as a fault, so nothing is said."""
    assert _stale(success=None, first=None) is False


def test_rule_names_are_stable() -> None:
    """Operators put these names in settings."""
    assert {rule.value for rule in HealthRule} == {
        "overdue",
        "backlog",
        "stuck",
        "failing",
        "stale",
        "other",
    }


@pytest.mark.parametrize(("streak", "expected"), [(3, 10), (5, 10), (8, 16)])
def test_a_long_failure_streak_looks_further_back(streak: int, expected: int) -> None:
    """Ten runs, or room for the streak among runs with no outcome."""
    job = JobDefinition(job_key="x", failure_streak=streak)
    assert runs_examined(job) == expected


def test_a_modules_own_rules_cannot_fail_readiness() -> None:
    """The public probe never runs them, so the two answers could disagree."""
    with pytest.raises(ValidationError):
        JobDefinition(job_key="x", fail_on=frozenset({HealthRule.OTHER}))
