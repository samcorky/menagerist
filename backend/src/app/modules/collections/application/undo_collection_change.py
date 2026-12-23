"""Put back what an earlier change to a collection changed."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from app.modules.collections.application.add_items_to_collection import (
    AddItemsToCollection,
    AddItemsToCollectionCommand,
)
from app.modules.collections.application.permissions import CollectionPermission
from app.modules.collections.application.remove_items_from_collection import (
    RemoveItemsFromCollection,
    RemoveItemsFromCollectionCommand,
)
from app.modules.collections.application.update_collection import (
    UpdateCollection,
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
    collection_values,
)
from app.modules.collections.domain.errors import (
    CollectionNotFoundError,
    HistoryEntryNotFoundError,
    NotUndoableError,
)
from app.modules.collections.ports.unit_of_work import CollectionsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import DomainError
from app.shared_kernel.undo import REMOVE, Skipped, SkipReason, plan_undo

if TYPE_CHECKING:
    from app.modules.collections.domain.collection_history import CollectionHistoryEntry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

_NOT_UNDOABLE = "Only a change to a collection's own details or items can be undone"

# What of a collection's own fields can be set again: not its slug or totals.
_SETTABLE = frozenset({"name", "description", "definition"})


@dataclass(kw_only=True)
class UndoCollectionChangeCommand:
    """Request to put back an entry about a collection, all of it or named fields."""

    collection_id: uuid.UUID
    entry_id: uuid.UUID
    fields: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class CollectionUndoOutcome:
    """What an undo put back and what it left alone."""

    entry_id: uuid.UUID
    collection_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]


class UndoCollectionChange(
    CommandHandler[
        CollectionsUnitOfWork, UndoCollectionChangeCommand, CollectionUndoOutcome
    ]
):
    """Undo a change to a collection as a new change that names it.

    A field is put back only while the collection still holds what that entry made
    it. A change of name, description or conditions can be put back, and so can
    items added to or taken off a manual collection. Its creation, deletion, slug and
    totals cannot.
    """

    access: ClassVar[Access] = Content(CollectionPermission.COLLECTION_WRITE)

    def __init__(
        self,
        uow: CollectionsUnitOfWork,
        guard: AccessGuard,
        update: UpdateCollection,
        add_items: AddItemsToCollection,
        remove_items: RemoveItemsFromCollection,
    ) -> None:
        super().__init__(uow, guard)
        self._update = update
        self._add_items = add_items
        self._remove_items = remove_items

    async def _handle(
        self, command: UndoCollectionChangeCommand, actor: Actor
    ) -> CollectionUndoOutcome:
        """Plan against what the collection holds now, then apply and record."""
        scope = self.scope(actor)
        async with self._uow as repos:
            collection = await repos.collections.get(command.collection_id, scope=scope)
            if collection is None:
                raise CollectionNotFoundError(
                    f"Collection {command.collection_id} not found"
                )
            entry = (
                None
                if repos.history is None
                else await repos.history.get(
                    command.collection_id, command.entry_id, scope=scope
                )
            )
            if entry is None:
                raise HistoryEntryNotFoundError("History entry not found")
            held = collection_values(collection)
        if entry.action in (
            CollectionAction.ITEMS_ADDED,
            CollectionAction.ITEMS_REMOVED,
        ):
            return await self._undo_membership(command, entry, actor)
        if entry.action is not CollectionAction.UPDATED:
            raise NotUndoableError(_NOT_UNDOABLE)
        plan = plan_undo(
            entry.changes, held, command.fields, settable=_SETTABLE.__contains__
        )
        if plan.restore:
            try:
                await self._update.handle(
                    _update_command(command, entry, plan.restore), actor
                )
            except DomainError:
                return _outcome(
                    entry,
                    command,
                    (),
                    (
                        *plan.skipped,
                        *(
                            Skipped(field=f, reason=SkipReason.NOT_ALLOWED)
                            for f in plan.restore
                        ),
                    ),
                )
        return _outcome(entry, command, tuple(plan.restore), plan.skipped)

    async def _undo_membership(
        self,
        command: UndoCollectionChangeCommand,
        entry: CollectionHistoryEntry,
        actor: Actor,
    ) -> CollectionUndoOutcome:
        """Take back items an entry added, or put back items it removed."""
        added = entry.action is CollectionAction.ITEMS_ADDED
        side = "new" if added else "old"
        total = entry.changes.get("count", {}).get(side, 0)
        ids = [uuid.UUID(i) for i in entry.changes.get("item_ids", {}).get(side, [])]
        if len(ids) != total:
            raise NotUndoableError(
                "Too many items changed at once to put back from the history"
            )
        if command.fields is not None and "item_ids" not in command.fields:
            return _outcome(entry, command, (), ())
        if added:
            await self._remove_items.handle(
                RemoveItemsFromCollectionCommand(
                    collection_id=command.collection_id,
                    item_ids=ids,
                    cause=CollectionCause.UNDO,
                    undoes=entry.id,
                ),
                actor,
            )
        else:
            await self._add_items.handle(
                AddItemsToCollectionCommand(
                    collection_id=command.collection_id,
                    item_ids=ids,
                    cause=CollectionCause.UNDO,
                    undoes=entry.id,
                ),
                actor,
            )
        return _outcome(entry, command, ("item_ids",), ())


def _outcome(
    entry: CollectionHistoryEntry,
    command: UndoCollectionChangeCommand,
    restored: tuple[str, ...],
    skipped: tuple[Skipped, ...],
) -> CollectionUndoOutcome:
    return CollectionUndoOutcome(
        entry_id=entry.id,
        collection_id=command.collection_id,
        restored=restored,
        skipped=skipped,
    )


def _or(value: Any, empty: Any) -> Any:  # noqa: ANN401 - whatever the field held
    return empty if value is REMOVE or value is None else value


def _update_command(
    command: UndoCollectionChangeCommand,
    entry: CollectionHistoryEntry,
    restore: dict[str, Any],
) -> UpdateCollectionCommand:
    out = UpdateCollectionCommand(
        collection_id=command.collection_id,
        cause=CollectionCause.UNDO,
        undoes=entry.id,
    )
    if "name" in restore:
        out.name = restore["name"]
    if "description" in restore:
        out.description = _or(restore["description"], "")
    if "definition" in restore:
        out.definition = restore["definition"]
    return out
