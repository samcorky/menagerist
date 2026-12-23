"""Put back what an earlier change to an item changed, where it still stands."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.errors import (
    HistoryEntryNotFoundError,
    NodeNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    item_values,
)
from app.modules.graph.domain.undo import REMOVE, Skipped, SkipReason, plan_undo
from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ConflictError, DomainError

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UndoItemChangeCommand:
    """Request to put back an entry's changes, all of them or the named fields."""

    item_id: uuid.UUID
    entry_id: uuid.UUID
    fields: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class UndoOutcome:
    """What an undo put back and what it left alone."""

    entry_id: uuid.UUID
    item_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]


def undoable_item_entry(entry: HistoryEntry | None) -> HistoryEntry:
    """Return `entry` if it is a change to an item's fields, or raise."""
    if entry is None:
        raise HistoryEntryNotFoundError("History entry not found")
    if entry.subject_kind is not SubjectKind.ITEM or (
        entry.kind is not HistoryKind.ITEM_UPDATED
    ):
        raise NotUndoableError("Only a change to an item's details can be undone")
    return entry


def update_for(
    node: Node, restore: dict[str, Any], entry: HistoryEntry
) -> UpdateNodeCommand:
    """The update that puts `restore` back on `node`, recorded as an undo."""
    command = UpdateNodeCommand(
        node_id=node.id,
        expected_version=node.updated_at,
        cause=ChangeCause.UNDO,
        undoes=entry.id,
    )
    attributes = {
        key: value for key, value in restore.items() if key.startswith("attributes.")
    }
    if attributes:
        command.attributes = _with_attributes(node.attributes, attributes)
    if "name" in restore:
        command.name = restore["name"]
    if "type" in restore:
        command.clear_type = restore["type"] is REMOVE
        command.type = None if command.clear_type else restore["type"]
    if "description" in restore:
        command.description = _or(restore["description"], "")
    if "tags" in restore:
        command.tags = _or(restore["tags"], [])
    if "extra_schema" in restore:  # one that was never there is left out by the plan
        command.extra_schema = restore["extra_schema"]
    return command


def _or(value: Any, empty: Any) -> Any:  # noqa: ANN401 - whatever the field holds
    """`value`, or `empty` where the field is to be taken away."""
    return empty if value is REMOVE else value


def _with_attributes(held: dict[str, Any], restore: dict[str, Any]) -> dict[str, Any]:
    """The item's attributes with each `attributes.<key>` put back or taken away."""
    merged = dict(held)
    for key, value in restore.items():
        name = key.removeprefix("attributes.")
        if value is REMOVE:
            merged.pop(name, None)
        else:
            merged[name] = value
    return merged


class UndoItemChange(
    CommandHandler[GraphUnitOfWork, UndoItemChangeCommand, UndoOutcome]
):
    """Undo an entry as a new change that names it; history is never rewritten.

    A field is put back only where the item still holds what that entry made it.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self, uow: GraphUnitOfWork, guard: AccessGuard, update: UpdateNode
    ) -> None:
        super().__init__(uow, guard)
        self._update = update

    async def _handle(
        self, command: UndoItemChangeCommand, actor: Actor
    ) -> UndoOutcome:
        """Plan against the item as it is now, then apply and record the undo."""
        scope = self.scope(actor)
        async with self._uow as repos:
            entry = undoable_item_entry(await _entry(repos, command.entry_id, scope))
            if entry.subject_id != command.item_id:
                raise HistoryEntryNotFoundError("History entry not found")
            node = await repos.nodes.get(entry.subject_id, scope=scope)
            if node is None:
                raise NodeNotFoundError(f"Node {entry.subject_id} not found")
            self._guard.assert_can_modify(actor, node.owner_id)
        plan = plan_undo(entry.changes, item_values(node), command.fields)
        skipped = plan.skipped
        restored = tuple(plan.restore)
        if plan.restore:
            try:
                await self._update.handle(update_for(node, plan.restore, entry), actor)
            except ConflictError:
                raise
            except DomainError as error:
                logger.info("undo refused", entry_id=entry.id, error=str(error))
                restored = ()
                skipped = (
                    *skipped,
                    *(
                        Skipped(field=key, reason=SkipReason.NOT_ALLOWED)
                        for key in plan.restore
                    ),
                )
        return UndoOutcome(
            entry_id=entry.id, item_id=node.id, restored=restored, skipped=skipped
        )


async def _entry(
    repos: GraphRepos, entry_id: uuid.UUID, scope: ContentFilter
) -> HistoryEntry | None:
    """The entry, or `None` where history is not kept."""
    return (
        None
        if repos.history is None
        else await repos.history.get(entry_id, scope=scope)
    )
