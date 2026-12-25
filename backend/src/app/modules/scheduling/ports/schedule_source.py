"""The effective schedule for a registered job."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Collection


class ScheduleSource(Protocol):
    """Read deployment schedules now and layered settings later."""

    async def schedule_for(self, schedule_key: str) -> str | None:
        """Return a cron expression, or None when scheduling is disabled."""
        ...

    async def schedules_for(
        self, schedule_keys: Collection[str]
    ) -> dict[str, str | None]:
        """Return the expression for each key, read once for all of them."""
        ...
