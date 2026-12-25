"""Calendar evaluator contracts and DST-aware next-fire previews."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest

from app.modules.scheduling.adapters.platform.cron import CronSchedule
from app.modules.scheduling.adapters.platform.cron_evaluator import (
    CronScheduleEvaluator,
)
from app.modules.scheduling.adapters.platform.in_memory_schedule_evaluator import (
    InMemoryScheduleEvaluator,
)

if TYPE_CHECKING:
    from app.modules.scheduling.ports.schedule_evaluator import ScheduleEvaluator

NOW = datetime(2026, 10, 26, 3, tzinfo=UTC)
EXPRESSION = "0 3 * * *"


@pytest.fixture(params=["cron", "in_memory"])
def evaluator(request: pytest.FixtureRequest) -> ScheduleEvaluator:
    """Both adapters answer the same absolute-time questions."""
    if request.param == "cron":
        return CronScheduleEvaluator()
    return InMemoryScheduleEvaluator({EXPRESSION: [NOW, NOW + timedelta(days=1)]})


async def test_calendar_interval_boundaries(evaluator: ScheduleEvaluator) -> None:
    """Include the upper boundary; exclude the lower and current preview instants."""
    assert (
        await evaluator.latest_fire(
            EXPRESSION, "UTC", after=NOW - timedelta(hours=1), until=NOW
        )
        == NOW
    )
    assert (
        await evaluator.latest_fire(
            EXPRESSION, "UTC", after=NOW, until=NOW + timedelta(hours=1)
        )
        is None
    )
    assert await evaluator.next_fire(EXPRESSION, "UTC", after=NOW) == NOW + timedelta(
        days=1
    )


async def test_empty_in_memory_calendar() -> None:
    """Fixtures can model a calendar with no matching occurrence."""
    evaluator = InMemoryScheduleEvaluator({EXPRESSION: []})
    assert (
        await evaluator.latest_fire(
            EXPRESSION, "UTC", after=NOW, until=NOW + timedelta(days=1)
        )
        is None
    )
    assert await evaluator.next_fire(EXPRESSION, "UTC", after=NOW) is None


async def test_next_preview_handles_both_dst_transitions() -> None:
    """Calendar previews use the same DST rules as scheduling evaluation."""
    evaluator = CronScheduleEvaluator()
    spring = datetime(2026, 3, 29, 0, tzinfo=UTC)
    assert await evaluator.next_fire(
        "30 1 * * *", "Europe/London", after=spring
    ) == datetime(2026, 3, 29, 1, tzinfo=UTC)
    autumn = datetime(2026, 10, 25, 1, tzinfo=UTC)
    assert await evaluator.next_fire(
        "30 1 * * *", "Europe/London", after=autumn
    ) == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)


@pytest.mark.parametrize("expression", ["*/5 * * * *", "30 1 * * *", "0 */6 * * *"])
@pytest.mark.parametrize("change", [datetime(2026, 3, 29), datetime(2026, 10, 25)])
async def test_the_latest_fire_matches_a_full_search_around_clock_changes(
    expression: str, change: datetime
) -> None:
    """Trying the end of the window first never changes the answer."""
    zone = "Europe/London"
    schedule = CronSchedule(expression=expression, zone=ZoneInfo(zone))
    for quarter in range(0, 4 * 60, 3):
        until = change.replace(tzinfo=UTC) + timedelta(minutes=15 * quarter)
        after = until - timedelta(days=7)
        assert await CronScheduleEvaluator().latest_fire(
            expression, zone, after=after, until=until
        ) == max(schedule.fires_between(after, until))


async def test_a_rare_schedule_is_found_in_the_whole_window() -> None:
    """A fire older than the short searches still counts."""
    assert await CronScheduleEvaluator().latest_fire(
        "0 3 1 * *", "UTC", after=NOW - timedelta(days=62), until=NOW
    ) == datetime(2026, 10, 1, 3, tzinfo=UTC)
