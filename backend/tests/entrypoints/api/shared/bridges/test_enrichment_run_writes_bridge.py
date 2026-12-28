"""An enrich run's writes are put back through the graph's bulk undo."""

import uuid
from typing import TYPE_CHECKING, cast

from app.entrypoints.api.shared.bridges.enrichment_run_writes import (
    GraphRunWrites,
    get_run_writes,
)
from app.modules.graph.application.undo_entry import EntryUndone
from app.modules.graph.application.undo_run import UndoRunCommand, UndoRunOutcome
from app.modules.graph.domain.errors import HistoryEntryNotFoundError
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from app.modules.graph.application.undo_run import UndoRun

ALICE = Actor(id=uuid.uuid4(), roles=frozenset({"member"}))
RUN = uuid.uuid4()
ONE, TWO = uuid.uuid4(), uuid.uuid4()


class _Undo:
    def __init__(self, outcome: UndoRunOutcome | None) -> None:
        self.outcome = outcome
        self.asked: list[tuple[UndoRunCommand, Actor]] = []

    async def handle(self, command: UndoRunCommand, actor: Actor) -> UndoRunOutcome:
        self.asked.append((command, actor))
        if self.outcome is None:
            raise HistoryEntryNotFoundError("That bulk action was not found")
        return self.outcome


def _done(subject: uuid.UUID, *restored: str) -> EntryUndone:
    return EntryUndone(
        entry_id=uuid.uuid4(), subject_id=subject, restored=restored, skipped=()
    )


async def test_each_item_with_something_put_back_is_counted_once() -> None:
    """A field and a link entry on one item make one item; a skipped one, none."""
    undo = _Undo(
        UndoRunOutcome(
            run_id=RUN,
            undo_run_id=uuid.uuid4(),
            items=(_done(ONE, "year"), _done(ONE, "link"), _done(TWO)),
        )
    )

    put_back = await get_run_writes(cast("UndoRun", undo)).put_back(RUN, ALICE)

    assert put_back == 1
    assert undo.asked == [(UndoRunCommand(run_id=RUN), ALICE)]


async def test_a_run_that_wrote_nothing_puts_nothing_back() -> None:
    """Or one already put back: its history has nothing left of it."""
    writes = GraphRunWrites(cast("UndoRun", _Undo(None)))

    assert await writes.put_back(RUN, ALICE) == 0
