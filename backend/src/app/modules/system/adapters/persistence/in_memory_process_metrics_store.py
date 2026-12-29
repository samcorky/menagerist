"""In-memory process counts for tests."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.system.domain.metrics import ProcessSample


class InMemoryProcessMetricsStore:
    """Keeps each process's latest counts in a dictionary."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[datetime, tuple[ProcessSample, ...]]] = {}

    async def save(
        self, process_id: str, samples: tuple[ProcessSample, ...], at: datetime
    ) -> None:
        """Replace the process's counts."""
        self.entries[process_id] = (at, samples)

    async def get(self, process_id: str) -> tuple[ProcessSample, ...]:
        """The process's counts, or none."""
        entry = self.entries.get(process_id)
        return () if entry is None else entry[1]

    async def written_before(
        self, before: datetime, *, keep: str
    ) -> dict[str, tuple[ProcessSample, ...]]:
        """Processes other than `keep` that last saved before `before`."""
        return {
            key: samples
            for key, (at, samples) in sorted(self.entries.items())
            if key != keep and at < before
        }

    async def remove(self, process_ids: Collection[str]) -> None:
        """Drop these processes."""
        for key in process_ids:
            self.entries.pop(key, None)

    async def written_since(
        self, since: datetime, *, also: str
    ) -> list[tuple[ProcessSample, ...]]:
        """Counts saved at or after `since`, and `also`'s, by process id."""
        return [
            samples
            for key, (at, samples) in sorted(self.entries.items())
            if at >= since or key == also
        ]
