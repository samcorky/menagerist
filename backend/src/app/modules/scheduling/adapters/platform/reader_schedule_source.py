"""Schedules that an administrator may change, resolved through the settings reader."""

from typing import TYPE_CHECKING

from app.shared_kernel.settings import SettingKey

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from app.shared_kernel.settings import SettingsReader


class ReaderScheduleSource:
    """Answer live schedule keys from the reader and the rest from a fixed snapshot.

    A live key names a tunable setting, so the answer follows the deployment pin, then
    the administrator's value, then the default. A new reader answers each question, so
    a schedule saved through any process is seen at once. The other keys are
    deployment values that nothing edits at runtime.
    """

    def __init__(
        self,
        reader: Callable[[], SettingsReader],
        *,
        live: Collection[str],
        static: Mapping[str, str],
    ) -> None:
        self._reader = reader
        self._live = frozenset(live)
        self._static = dict(static)

    async def schedule_for(self, schedule_key: str) -> str | None:
        """Return a cron expression; an empty value turns the job off."""
        return (await self.schedules_for([schedule_key]))[schedule_key]

    async def schedules_for(
        self, schedule_keys: Collection[str]
    ) -> dict[str, str | None]:
        """Answer every key from one reader, which reads the saved rows only once."""
        reader = self._reader()
        return {
            key: (
                await reader.get(SettingKey[str](key))
                if key in self._live
                else self._static[key]
            )
            or None
            for key in schedule_keys
        }
