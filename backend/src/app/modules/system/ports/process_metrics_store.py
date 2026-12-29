"""Where each web and scheduler process keeps what it has counted."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.system.domain.metrics import ProcessSample


class ProcessMetricsStore(Protocol):
    """One entry per process, replaced each time that process saves its counts."""

    async def save(
        self, process_id: str, samples: tuple[ProcessSample, ...], at: datetime
    ) -> None:
        """Keep `samples` as `process_id`'s counts, written at `at`."""
        ...

    async def get(self, process_id: str) -> tuple[ProcessSample, ...]:
        """`process_id`'s counts, held until the transaction ends; none if absent."""
        ...

    async def written_before(
        self, before: datetime, *, keep: str
    ) -> dict[str, tuple[ProcessSample, ...]]:
        """Processes other than `keep` that last saved before `before`.

        They are held until the transaction ends; a process another transaction
        holds already is left out, so two callers never take the same one.
        """
        ...

    async def remove(self, process_ids: Collection[str]) -> None:
        """Forget these processes."""
        ...

    async def written_since(
        self, since: datetime, *, also: str
    ) -> list[tuple[ProcessSample, ...]]:
        """The counts of every process that saved at or after `since`, and `also`'s."""
        ...
