"""Times put relative to now, worded as the web app words them.

`format_relative_time` follows the web app's `formatRelativeTime` (date-fns'
`formatDistance`, English) and `describe_expiry` its `describeExpiry`; both sides are
tested against `shared/contracts/relative-time.json`.
"""

import math
from datetime import UTC, datetime, timedelta

_MINUTES_IN_DAY = 1440
_MINUTES_IN_MONTH = 43200
_JUST_NOW = timedelta(seconds=30)
_SOON = timedelta(days=14)
_DAY = timedelta(days=1)


def _parse(value: str | datetime) -> datetime | None:
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _round(value: float) -> int:
    """JavaScript's `Math.round`: halves go up, as date-fns expects."""
    return math.floor(value + 0.5)


def _count(count: int, one: str, many: str) -> str:
    return one if count == 1 else many.format(count)


def _whole_months(earlier: datetime, later: datetime) -> int:
    """Calendar months from `earlier` to `later`, as date-fns' `differenceInMonths`."""
    months = (later.year - earlier.year) * 12 + later.month - earlier.month
    shifted = (later.day, later.time()) < (earlier.day, earlier.time())
    return months - 1 if shifted and months > 0 else months


def _short_distance(minutes: int) -> str:
    """Up to a month: minutes, hours or days."""
    if minutes < 1:
        return "less than a minute"
    if minutes < 45:
        return _count(minutes, "1 minute", "{} minutes")
    if minutes < 90:
        return "about 1 hour"
    if minutes < _MINUTES_IN_DAY:
        return _count(_round(minutes / 60), "about 1 hour", "about {} hours")
    if minutes < 2520:
        return "1 day"
    return _count(_round(minutes / _MINUTES_IN_DAY), "1 day", "{} days")


def _distance(earlier: datetime, later: datetime) -> str:
    """date-fns' `formatDistance` between two times, without the "ago"."""
    minutes = _round(int((later - earlier).total_seconds()) / 60)
    if minutes < _MINUTES_IN_MONTH:
        return _short_distance(minutes)
    if minutes < 2 * _MINUTES_IN_MONTH:
        months = _round(minutes / _MINUTES_IN_MONTH)
        return _count(months, "about 1 month", "about {} months")
    months = _whole_months(earlier, later)
    if months < 12:
        return _count(_round(minutes / _MINUTES_IN_MONTH), "1 month", "{} months")
    years, rest = divmod(months, 12)
    if rest < 3:
        return _count(years, "about 1 year", "about {} years")
    if rest < 9:
        return _count(years, "over 1 year", "over {} years")
    return _count(years + 1, "almost 1 year", "almost {} years")


def format_relative_time(value: str | datetime, now: datetime | None = None) -> str:
    """When something happened: "just now", "about 2 hours ago", "3 days ago".

    Within 30 seconds either way, and any future time, is "just now"; text that is
    not a time comes back as it is.
    """
    moment = _parse(value)
    if moment is None:
        return str(value)
    now = now or datetime.now(UTC)
    if moment > now or now - moment < _JUST_NOW:
        return "just now"
    return f"{_distance(moment, now)} ago"


def _remaining(expires_at: str | datetime, now: datetime | None) -> timedelta | None:
    moment = _parse(expires_at)
    return None if moment is None else moment - (now or datetime.now(UTC))


def describe_expiry(
    expires_at: str | datetime | None, now: datetime | None = None
) -> str:
    """Word a token's expiry: "Expires in 12 days", "Expires today", "Expired"."""
    if expires_at is None:
        return "Never expires"
    remaining = _remaining(expires_at, now)
    if remaining is None:
        return str(expires_at)
    if remaining <= timedelta(0):
        return "Expired"
    if remaining < _DAY:
        return "Expires today"
    days = remaining // _DAY
    return "Expires tomorrow" if days == 1 else f"Expires in {days} days"


def expires_soon(
    expires_at: str | datetime | None, now: datetime | None = None
) -> bool:
    """Whether it expires within 14 days and has not expired yet."""
    if expires_at is None:
        return False
    remaining = _remaining(expires_at, now)
    return remaining is not None and timedelta(0) < remaining <= _SOON
