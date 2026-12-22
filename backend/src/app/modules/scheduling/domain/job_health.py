"""The rules a job's health is judged by, kept free of storage and clocks."""

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime, timedelta


class HealthRule(StrEnum):
    """Stable names for the job checks, so an operator can switch one off."""

    OVERDUE = "overdue"
    BACKLOG = "backlog"
    STUCK = "stuck"
    FAILING = "failing"
    STALE = "stale"


def is_stale(
    *,
    now: datetime,
    last_success: datetime | None,
    first_run: datetime | None,
    interval: timedelta,
    intervals: int,
) -> bool:
    """No success for more than `intervals` of the job's own schedule.

    A job that has never succeeded counts from its first run, and one that has never
    run at all is not stale: a fresh install looks the same as a fault.
    """
    since = last_success or first_run
    return since is not None and now - since > interval * intervals
