"""Putting back one history entry: the rules shared by an undo of one and of a run."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

from app.modules.graph.application.delete_edge import DeleteEdge, DeleteEdgeCommand
from app.modules.graph.application.restore_edge import RestoreEdge, RestoreEdgeCommand
from app.modules.graph.application.restore_edge_type import (
    RestoreEdgeType,
    RestoreEdgeTypeCommand,
)
from app.modules.graph.application.restore_node import RestoreNode, RestoreNodeCommand
from app.modules.graph.application.restore_node_type import (
    RestoreNodeType,
    RestoreNodeTypeCommand,
)
from app.modules.graph.application.update_edge import UpdateEdge, UpdateEdgeCommand
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.errors import (
    EdgeNotFoundError,
    HistoryEntryNotFoundError,
    NodeNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    connection_values,
    item_values,
)
from app.modules.graph.domain.undo import (
    REMOVE,
    Skipped,
    SkipReason,
    can_set_connection,
    plan_undo,
)
from app.shared_kernel.errors import ConflictError, DomainError

if TYPE_CHECKING:
    from collections.abc import Collection

    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.file_undo import FileUndo
    from app.modules.graph.ports.link_undo import LinkUndo
    from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

# What the history can put back: the entry kinds with an undo.
UNDOABLE: frozenset[tuple[SubjectKind, HistoryKind]] = frozenset(
    {
        (SubjectKind.ITEM, HistoryKind.ITEM_UPDATED),
        (SubjectKind.ITEM, HistoryKind.ITEM_DELETED),
        (SubjectKind.CONNECTION, HistoryKind.CONNECTION_ADDED),
        (SubjectKind.CONNECTION, HistoryKind.CONNECTION_UPDATED),
        (SubjectKind.CONNECTION, HistoryKind.CONNECTION_REMOVED),
        (SubjectKind.NODE_TYPE, HistoryKind.TYPE_DELETED),
        (SubjectKind.EDGE_TYPE, HistoryKind.TYPE_DELETED),
        (SubjectKind.MEDIA, HistoryKind.MEDIA_ADDED),
        (SubjectKind.MEDIA, HistoryKind.MEDIA_UPDATED),
        (SubjectKind.MEDIA, HistoryKind.MEDIA_REMOVED),
        (SubjectKind.ENRICHMENT_LINK, HistoryKind.LINK_ADDED),
        (SubjectKind.ENRICHMENT_LINK, HistoryKind.LINK_UPDATED),
        (SubjectKind.ENRICHMENT_LINK, HistoryKind.LINK_REMOVED),
    }
)


@dataclass(frozen=True, kw_only=True)
class EntryUndone:
    """What undoing one entry did.

    `reversed` is set when a whole addition or removal was reversed (an item or a
    connection brought back, or a new connection taken away); otherwise `restored`
    names the fields put back.
    """

    entry_id: uuid.UUID
    subject_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]
    reversed: bool = False


def undoable(entry: HistoryEntry | None) -> HistoryEntry:
    """Return `entry` if the history can put it back, or raise."""
    if entry is None:
        raise HistoryEntryNotFoundError("History entry not found")
    if (entry.subject_kind, entry.kind) not in UNDOABLE:
        raise NotUndoableError(
            "Only a change to an item or a connection can be undone here"
        )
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
    attributes = {k: v for k, v in restore.items() if k.startswith("attributes.")}
    if attributes:
        command.attributes = with_attributes(node.attributes, attributes)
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


def with_attributes(held: dict[str, Any], restore: dict[str, Any]) -> dict[str, Any]:
    """`held` with each `attributes.<key>` put back or taken away."""
    merged = dict(held)
    for key, value in restore.items():
        name = key.removeprefix("attributes.")
        if value is REMOVE:
            merged.pop(name, None)
        else:
            merged[name] = value
    return merged


class EntryUndoer:
    """Undo one entry through the ordinary use cases, so their rules still apply."""

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        *,
        update_node: UpdateNode,
        update_edge: UpdateEdge,
        delete_edge: DeleteEdge,
        restore_node: RestoreNode,
        restore_edge: RestoreEdge,
        restore_node_type: RestoreNodeType,
        restore_edge_type: RestoreEdgeType,
        files: FileUndo | None = None,
        links: LinkUndo | None = None,
    ) -> None:
        self._uow = uow
        self._guard = guard
        self._update_node = update_node
        self._update_edge = update_edge
        self._delete_edge = delete_edge
        self._restore_node = restore_node
        self._restore_edge = restore_edge
        self._restore_node_type = restore_node_type
        self._restore_edge_type = restore_edge_type
        self._files = files
        self._links = links

    async def undo(
        self,
        entry: HistoryEntry,
        actor: Actor,
        scope: ContentFilter,
        *,
        run_id: uuid.UUID | None = None,
        fields: Collection[str] | None = None,
        raise_conflicts: bool = False,
    ) -> EntryUndone:
        """Put `entry` back; a refusal is reported, not raised.

        A conflict (the item moved on while the undo was planned) is raised when
        `raise_conflicts` is set, so a single undo can answer 409.
        """
        try:
            return await self._dispatch(entry, actor, scope, run_id, fields)
        except ConflictError:
            if raise_conflicts:
                raise
            return _left(entry, SkipReason.NOT_ALLOWED)
        except DomainError as error:
            logger.info("undo refused", entry_id=entry.id, error=str(error))
            return _left(entry, SkipReason.NOT_ALLOWED)

    async def _dispatch(
        self,
        entry: HistoryEntry,
        actor: Actor,
        scope: ContentFilter,
        run_id: uuid.UUID | None,
        fields: Collection[str] | None,
    ) -> EntryUndone:
        kind = (entry.subject_kind, entry.kind)
        if kind == (SubjectKind.ITEM, HistoryKind.ITEM_UPDATED):
            return await self._item_fields(entry, actor, scope, run_id, fields)
        if kind == (SubjectKind.ITEM, HistoryKind.ITEM_DELETED):
            await self._restore_node.handle(
                RestoreNodeCommand(
                    node_id=entry.subject_id,
                    cause=ChangeCause.UNDO,
                    run_id=run_id,
                    undoes=entry.id,
                ),
                actor,
            )
            return _reversed(entry)
        if kind == (SubjectKind.CONNECTION, HistoryKind.CONNECTION_UPDATED):
            return await self._connection_fields(entry, actor, scope, run_id, fields)
        if kind == (SubjectKind.CONNECTION, HistoryKind.CONNECTION_REMOVED):
            await self._restore_edge.handle(
                RestoreEdgeCommand(
                    edge_id=entry.subject_id,
                    cause=ChangeCause.UNDO,
                    run_id=run_id,
                    undoes=entry.id,
                ),
                actor,
            )
            return _reversed(entry)
        if kind == (SubjectKind.CONNECTION, HistoryKind.CONNECTION_ADDED):
            return await self._take_away(entry, actor, scope, run_id)
        if entry.kind is HistoryKind.TYPE_DELETED:
            return await self._restore_type(entry, actor, run_id)
        if entry.subject_kind in (SubjectKind.MEDIA, SubjectKind.ENRICHMENT_LINK):
            return await self._elsewhere(entry, actor, run_id)
        return _left(entry, SkipReason.NOT_UNDOABLE)

    async def _restore_type(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> EntryUndone:
        """Bring a deleted item type or connection type back."""
        if entry.subject_kind is SubjectKind.NODE_TYPE:
            await self._restore_node_type.handle(
                RestoreNodeTypeCommand(
                    node_type_id=entry.subject_id, run_id=run_id, undoes=entry.id
                ),
                actor,
            )
        else:
            await self._restore_edge_type.handle(
                RestoreEdgeTypeCommand(
                    edge_type_id=entry.subject_id, run_id=run_id, undoes=entry.id
                ),
                actor,
            )
        return _reversed(entry)

    async def _elsewhere(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> EntryUndone:
        """A picture, file or match to a source, through the module that keeps it."""
        port = self._files if entry.subject_kind is SubjectKind.MEDIA else self._links
        if port is None:
            return _left(entry, SkipReason.NOT_UNDOABLE)
        done = await port.undo(entry, actor, run_id)
        return EntryUndone(
            entry_id=entry.id,
            subject_id=entry.subject_id,
            restored=done.restored,
            skipped=done.skipped,
            reversed=done.reversed,
        )

    async def _item_fields(
        self,
        entry: HistoryEntry,
        actor: Actor,
        scope: ContentFilter,
        run_id: uuid.UUID | None,
        fields: Collection[str] | None,
    ) -> EntryUndone:
        async with self._uow as repos:
            node = await repos.nodes.get(entry.subject_id, scope=scope)
            if node is None:
                raise NodeNotFoundError(f"Node {entry.subject_id} not found")
            self._guard.assert_can_modify(actor, node.owner_id)
        plan = plan_undo(entry.changes, item_values(node), fields)
        if plan.restore:
            command = update_for(node, plan.restore, entry)
            command.run_id = run_id
            await self._update_node.handle(command, actor)
        return EntryUndone(
            entry_id=entry.id,
            subject_id=node.id,
            restored=tuple(plan.restore),
            skipped=plan.skipped,
        )

    async def _connection_fields(
        self,
        entry: HistoryEntry,
        actor: Actor,
        scope: ContentFilter,
        run_id: uuid.UUID | None,
        fields: Collection[str] | None,
    ) -> EntryUndone:
        async with self._uow as repos:
            edge = await repos.edges.get(entry.subject_id, scope=scope)
            if edge is None:
                raise EdgeNotFoundError(f"Edge {entry.subject_id} not found")
            self._guard.assert_can_modify(actor, edge.owner_id)
        plan = plan_undo(
            entry.changes, connection_values(edge), fields, settable=can_set_connection
        )
        if plan.restore:
            await self._update_edge.handle(
                UpdateEdgeCommand(
                    edge_id=edge.id,
                    attributes=_edge_attributes(edge, plan.restore),
                    cause=ChangeCause.UNDO,
                    run_id=run_id,
                    undoes=entry.id,
                ),
                actor,
            )
        return EntryUndone(
            entry_id=entry.id,
            subject_id=edge.id,
            restored=tuple(plan.restore),
            skipped=plan.skipped,
        )

    async def _take_away(
        self,
        entry: HistoryEntry,
        actor: Actor,
        scope: ContentFilter,
        run_id: uuid.UUID | None,
    ) -> EntryUndone:
        """Remove a connection that was added, if it is still there."""
        async with self._uow as repos:
            edge = await repos.edges.get(entry.subject_id, scope=scope)
        if edge is None:
            return _left(entry, SkipReason.CHANGED_SINCE)
        await self._delete_edge.handle(
            DeleteEdgeCommand(
                edge_id=edge.id,
                cause=ChangeCause.UNDO,
                run_id=run_id,
                undoes=entry.id,
            ),
            actor,
        )
        return _reversed(entry)


def _edge_attributes(edge: Edge, restore: dict[str, Any]) -> dict[str, Any]:
    return with_attributes(edge.attributes, restore)


def _left(entry: HistoryEntry, reason: SkipReason) -> EntryUndone:
    """An entry that was not put back, for a stated reason."""
    return EntryUndone(
        entry_id=entry.id,
        subject_id=entry.subject_id,
        restored=(),
        skipped=(Skipped(field=entry.kind.value, reason=reason),),
    )


def _reversed(entry: HistoryEntry) -> EntryUndone:
    return EntryUndone(
        entry_id=entry.id,
        subject_id=entry.subject_id,
        restored=(),
        skipped=(),
        reversed=True,
    )
