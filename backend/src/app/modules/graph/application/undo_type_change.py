"""Put back what an earlier change to an item type or connection type changed."""

import copy
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.undo_item_change import UndoOutcome
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.application.update_node_type import (
    UpdateNodeType,
    UpdateNodeTypeCommand,
)
from app.modules.graph.domain.errors import (
    EdgeTypeNotFoundError,
    HistoryEntryNotFoundError,
    NodeTypeNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryKind,
    SubjectKind,
    edge_type_values,
    node_type_values,
)
from app.modules.graph.domain.type_settings import TypeSettings
from app.modules.graph.domain.undo import (
    REMOVE,
    Skipped,
    SkipReason,
    can_set_edge_type,
    can_set_node_type,
    plan_undo,
)
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ConflictError, DomainError

if TYPE_CHECKING:
    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class UndoTypeChangeCommand:
    """Request to put back an entry about a type, all of it or the named fields."""

    subject_kind: SubjectKind
    type_id: uuid.UUID
    entry_id: uuid.UUID
    fields: tuple[str, ...] | None = None


class UndoTypeChange(
    CommandHandler[GraphUnitOfWork, UndoTypeChangeCommand, UndoOutcome]
):
    """Undo a change to a type as a new change that names it.

    A field is put back only while the type still holds what that entry made it. Only
    a change to the type's own fields can be put back here: its creation, removal and
    the clearing of a field's values are not, and nor is its parent or an edge type's
    slug.
    """

    access: ClassVar[Access] = Content(GraphPermission.TYPE_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        update_node_type: UpdateNodeType,
        update_edge_type: UpdateEdgeType,
    ) -> None:
        super().__init__(uow, guard)
        self._update_node_type = update_node_type
        self._update_edge_type = update_edge_type

    async def _handle(
        self, command: UndoTypeChangeCommand, actor: Actor
    ) -> UndoOutcome:
        """Plan against what the type holds now, then apply and record the undo."""
        scope = self.scope(actor)
        is_node = command.subject_kind is SubjectKind.NODE_TYPE
        async with self._uow as repos:
            entry = (
                None
                if repos.history is None
                else await repos.history.get(command.entry_id, scope=scope)
            )
            entry = _undoable(entry, command)
            if is_node:
                node_type = await repos.node_types.get(command.type_id, scope=scope)
                if node_type is None:
                    raise NodeTypeNotFoundError(f"NodeType {command.type_id} not found")
                held, schema = node_type_values(node_type), node_type.attributes_schema
                stored = node_type.settings.to_stored()
            else:
                edge_type = await repos.edge_types.get(command.type_id, scope=scope)
                if edge_type is None:
                    raise EdgeTypeNotFoundError(
                        f"Edge type {command.type_id} not found"
                    )
                held, schema = edge_type_values(edge_type), edge_type.attributes_schema
                stored = {}
        plan = plan_undo(
            entry.changes,
            held,
            command.fields,
            settable=can_set_node_type if is_node else can_set_edge_type,
        )
        if plan.restore:
            try:
                if is_node:
                    await self._update_node_type.handle(
                        _node_command(command, entry, plan.restore, schema, stored),
                        actor,
                    )
                else:
                    await self._update_edge_type.handle(
                        _edge_command(command, entry, plan.restore, schema), actor
                    )
            except ConflictError:
                raise
            except DomainError:
                return UndoOutcome(
                    entry_id=entry.id,
                    item_id=command.type_id,
                    restored=(),
                    skipped=(
                        *plan.skipped,
                        *(
                            Skipped(field=f, reason=SkipReason.NOT_ALLOWED)
                            for f in plan.restore
                        ),
                    ),
                )
        return UndoOutcome(
            entry_id=entry.id,
            item_id=command.type_id,
            restored=tuple(plan.restore),
            skipped=plan.skipped,
        )


def _undoable(
    entry: HistoryEntry | None, command: UndoTypeChangeCommand
) -> HistoryEntry:
    if (
        entry is None
        or entry.subject_kind is not command.subject_kind
        or entry.subject_id != command.type_id
    ):
        raise HistoryEntryNotFoundError("History entry not found")
    if entry.kind is not HistoryKind.TYPE_UPDATED:
        raise NotUndoableError("Only a change to a type's own fields can be undone")
    return entry


def _or(value: Any, empty: Any) -> Any:  # noqa: ANN401 - whatever the field holds
    return empty if value is REMOVE else value


def schema_with(
    schema: dict[str, Any] | None, restore: dict[str, Any]
) -> dict[str, Any] | None:
    """`schema` with its fields and `required` put back, or None if untouched."""
    keys = [k for k in restore if k == "required" or k.startswith("fields.")]
    if not keys:
        return None
    merged: dict[str, Any] = copy.deepcopy(schema) if schema else {"type": "object"}
    properties: dict[str, Any] = merged.setdefault("properties", {})
    for key in keys:
        value = restore[key]
        if key == "required":
            merged["required"] = _or(value, [])
            continue
        name = key.removeprefix("fields.")
        if value is REMOVE:
            properties.pop(name, None)
        else:
            properties[name] = value
    return merged


def _settings_with(stored: dict[str, Any], restore: dict[str, Any]) -> TypeSettings:
    """The type's own settings with each `settings.<name>` put back or taken away."""
    merged = dict(stored)
    for key, value in restore.items():
        name = key.removeprefix("settings.")
        if value is REMOVE:
            merged.pop(name, None)
        else:
            merged[name] = value
    return TypeSettings.from_stored(merged)


def _node_command(
    command: UndoTypeChangeCommand,
    entry: HistoryEntry,
    restore: dict[str, Any],
    schema: dict[str, Any] | None,
    stored: dict[str, Any],
) -> UpdateNodeTypeCommand:
    out = UpdateNodeTypeCommand(
        node_type_id=command.type_id,
        cause=ChangeCause.UNDO,
        undoes=entry.id,
        attributes_schema=schema_with(schema, restore),
    )
    if "label" in restore:
        out.label = restore["label"]
    if "description" in restore:
        out.description = _or(restore["description"], "")
    for name in ("icon", "colour"):
        if name in restore:
            if restore[name] is REMOVE:
                setattr(out, f"clear_{name}", True)
            else:
                setattr(out, name, restore[name])
    settings = {k: v for k, v in restore.items() if k.startswith("settings.")}
    if settings:
        out.settings = _settings_with(stored, settings)
    return out


def _edge_command(
    command: UndoTypeChangeCommand,
    entry: HistoryEntry,
    restore: dict[str, Any],
    schema: dict[str, Any] | None,
) -> UpdateEdgeTypeCommand:
    out = UpdateEdgeTypeCommand(
        edge_type_id=command.type_id,
        cause=ChangeCause.UNDO,
        undoes=entry.id,
        attributes_schema=schema_with(schema, restore),
    )
    if "label" in restore:
        out.label = restore["label"]
    if "reverse_label" in restore:
        out.reverse_label = _or(restore["reverse_label"], "")
    if "description" in restore:
        out.description = _or(restore["description"], "")
    if "directional" in restore:
        out.directional = restore["directional"]
    if "holder" in restore:
        out.holder = restore["holder"]
    for name in ("source_types", "target_types"):
        if name in restore:
            setattr(out, name, tuple(_or(restore[name], [])))
    return out
