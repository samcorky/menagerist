"""Put back what a whole bulk run changed, entry by entry, where it still stands."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.undo_entry import EntryUndoer, EntryUndone
from app.modules.graph.domain.errors import HistoryEntryNotFoundError, NotUndoableError
from app.modules.graph.domain.history import ChangeCause, HistoryKind
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class UndoRunCommand:
    """Request to put back everything one bulk run did."""

    run_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class UndoRunOutcome:
    """What undoing a run did: the run it is recorded under, and each entry."""

    run_id: uuid.UUID
    undo_run_id: uuid.UUID
    items: tuple[EntryUndone, ...]


class UndoRun(CommandHandler[GraphUnitOfWork, UndoRunCommand, UndoRunOutcome]):
    """Undo a bulk action as new changes that share one run and name what they undo.

    Each entry is judged on its own, as for a single one: a value that has changed
    since is left, and one that cannot be put back does not stop the others.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self, uow: GraphUnitOfWork, guard: AccessGuard, undoer: EntryUndoer
    ) -> None:
        super().__init__(uow, guard)
        self._undoer = undoer

    async def _handle(self, command: UndoRunCommand, actor: Actor) -> UndoRunOutcome:
        """Undo each entry of the run, newest first, under a new run."""
        scope = self.scope(actor)
        async with self._uow as repos:
            entries = (
                []
                if repos.history is None
                else await repos.history.list_for_run(command.run_id, scope=scope)
            )
        if not entries:
            raise HistoryEntryNotFoundError("That bulk action was not found")
        if any(entry.cause is ChangeCause.IMPORT for entry in entries):
            raise NotUndoableError("An import is undone from the import page.")
        undo_run = uuid.uuid7()
        # Newest first, except that a deleted type comes back before the items that
        # lost it, so they can take it again.
        ordered = sorted(entries, key=lambda e: e.kind is not HistoryKind.TYPE_DELETED)
        done = [
            await self._undoer.undo(entry, actor, scope, run_id=undo_run)
            for entry in ordered
        ]
        return UndoRunOutcome(
            run_id=command.run_id, undo_run_id=undo_run, items=tuple(done)
        )
