"""Put back what an earlier change to an item or connection changed."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.undo_entry import EntryUndoer, EntryUndone, undoable
from app.modules.graph.domain.errors import HistoryEntryNotFoundError
from app.modules.graph.domain.undo import Skipped
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class UndoItemChangeCommand:
    """Request to put back an entry's changes, all of them or the named fields."""

    item_id: uuid.UUID
    entry_id: uuid.UUID
    fields: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class UndoOutcome:
    """What an undo put back and what it left alone, for the item asked about."""

    entry_id: uuid.UUID
    item_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]
    reversed: bool = False

    @classmethod
    def of(cls, item_id: uuid.UUID, done: EntryUndone) -> UndoOutcome:
        """The outcome of undoing one entry, named by the item it was asked from."""
        return cls(
            entry_id=done.entry_id,
            item_id=item_id,
            restored=done.restored,
            skipped=done.skipped,
            reversed=done.reversed,
        )


class UndoItemChange(
    CommandHandler[GraphUnitOfWork, UndoItemChangeCommand, UndoOutcome]
):
    """Undo an entry as a new change that names it; history is never rewritten.

    A field is put back only where the thing still holds what that entry made it.
    The entry may be about the item or about one of its connections.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self, uow: GraphUnitOfWork, guard: AccessGuard, undoer: EntryUndoer
    ) -> None:
        super().__init__(uow, guard)
        self._undoer = undoer

    async def _handle(
        self, command: UndoItemChangeCommand, actor: Actor
    ) -> UndoOutcome:
        """Plan against what is there now, then apply and record the undo."""
        scope = self.scope(actor)
        async with self._uow as repos:
            found: HistoryEntry | None = (
                None
                if repos.history is None
                else await repos.history.get(command.entry_id, scope=scope)
            )
        entry = undoable(found)
        if command.item_id not in entry.item_ids:
            raise HistoryEntryNotFoundError("History entry not found")
        done = await self._undoer.undo(
            entry, actor, scope, fields=command.fields, raise_conflicts=True
        )
        return UndoOutcome.of(command.item_id, done)
