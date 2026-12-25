"""An in-memory `ImportUndoer`, told what each import did."""

from typing import TYPE_CHECKING

from app.modules.transfer.domain.item_import import UndoOutcome
from app.modules.transfer.ports.import_undoer import TakenBack

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter


class InMemoryImportUndoer:
    """Answers with what it was given, and remembers who asked."""

    def __init__(self) -> None:
        self.nothing_done = False
        self.result: TakenBack | Exception = TakenBack(outcome=UndoOutcome())
        self.undone: list[tuple[uuid.UUID, Actor]] = []

    async def did_anything(self, import_id: uuid.UUID) -> bool:
        """Yes, unless told it did nothing."""
        return not self.nothing_done

    async def undo(
        self, import_id: uuid.UUID, actor: Actor, progress: ProgressReporter
    ) -> TakenBack:
        """Return the result it was given, or raise it."""
        self.undone.append((import_id, actor))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result
