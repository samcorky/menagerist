"""Cron-backed schedule evaluation behind the application-facing port."""

from collections import deque
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.modules.scheduling.adapters.platform.cron import CronSchedule

if TYPE_CHECKING:
    from collections.abc import Iterable

# Cron can only be stepped forwards, so a frequent job over a long window takes
# thousands of steps. The end of the window is tried first.
_SHORT_SPANS = (timedelta(hours=6), timedelta(days=2))
# A search that starts inside a clock change can answer differently close to its start,
# so a fire only counts once it is this far past it.
_CLOCK_CHANGE = timedelta(hours=3)


class CronScheduleEvaluator:
    """Keep cron parsing and timezone rules in a driven adapter."""

    async def latest_fire(
        self, expression: str, timezone: str, *, after: datetime, until: datetime
    ) -> datetime | None:
        """Evaluate forward so spring-forward catch-up occurrences are preserved."""
        schedule = CronSchedule(expression=expression, zone=ZoneInfo(timezone))
        for span in _SHORT_SPANS:
            start = until - span
            if start <= after:
                break
            latest = _last(schedule.fires_between(start, until))
            if latest is not None and latest > start + _CLOCK_CHANGE:
                return latest
        return _last(schedule.fires_between(after, until))

    async def next_fire(
        self, expression: str, timezone: str, *, after: datetime
    ) -> datetime | None:
        """Use the same interval rules for next-run previews and execution."""
        fires = CronSchedule(
            expression=expression, zone=ZoneInfo(timezone)
        ).fires_between(after, datetime.max.replace(tzinfo=UTC))
        return next(fires, None)


def _last(fires: Iterable[datetime]) -> datetime | None:
    newest = deque(fires, maxlen=1)
    return newest[0] if newest else None
