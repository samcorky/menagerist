from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.metrics import (
    PROCESS_COUNTS_FRESH_FOR,
    RETIRED_PROCESS,
    ProcessSample,
    add_up,
)
from app.modules.system.ports.unit_of_work import SystemUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True, frozen=True)
class RecordProcessMetricsCommand:
    """What one web or scheduler process has counted since it started."""

    process_id: str
    samples: tuple[ProcessSample, ...]


class RecordProcessMetrics(
    CommandHandler[SystemUnitOfWork, RecordProcessMetricsCommand, None]
):
    """Keep a process's counts where a scrape from any container can add them up.

    Each process calls it on its own every minute and once more as it stops, with no
    person behind it. A process that has stopped saving has its counts added into the
    retired entry and is then forgotten, so the totals never go down when a process
    restarts and the table keeps one row per running process.
    """

    access: ClassVar[Access] = System()

    async def _handle(self, command: RecordProcessMetricsCommand, actor: Actor) -> None:
        now = datetime.now(UTC)
        async with self._uow as repos:
            store = repos.process_metrics
            await store.save(command.process_id, command.samples, now)
            stopped = await store.written_before(
                now - PROCESS_COUNTS_FRESH_FOR, keep=RETIRED_PROCESS
            )
            if stopped:
                retired = await store.get(RETIRED_PROCESS)
                await store.save(
                    RETIRED_PROCESS, add_up([retired, *stopped.values()]), now
                )
                await store.remove(stopped)
            await self._uow.commit()
