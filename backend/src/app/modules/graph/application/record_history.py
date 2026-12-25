"""Writing history from a use case, in the same unit of work as the change."""

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    connection_values,
    counts_as_own_edit,
    edge_type_values,
    item_values,
    node_type_values,
)
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.changes import changes_between, tracking
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator

    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.changes import Changes


async def record_item(
    repos: GraphRepos,
    item: Node,
    kind: HistoryKind,
    actor: Actor,
    changes: Changes | None = None,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
) -> None:
    """Add an entry about `item` as it now stands, noting the person's own work."""
    if kind is not HistoryKind.ITEM_DELETED and counts_as_own_edit(cause, run_id):
        item.edited_at = item.updated_at
        await repos.nodes.mark_edited(
            item.id, item.updated_at, scope=owner_scope(item.owner_id)
        )
    if repos.history is None:
        return
    await repos.history.add(
        HistoryEntry.for_item(
            item,
            kind,
            actor,
            changes,
            cause=cause,
            run_id=run_id,
            undoes=undoes,
            group_id=group_id,
        )
    )


async def record_created(
    repos: GraphRepos,
    item: Node,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
) -> None:
    """Record a new item, with everything it holds as new."""
    await record_item(
        repos,
        item,
        HistoryKind.ITEM_CREATED,
        actor,
        changes_between({}, item_values(item)),
        cause=cause,
        run_id=run_id,
    )


@asynccontextmanager
async def recording_item(
    repos: GraphRepos,
    item: Node,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
) -> AsyncIterator[None]:
    """Record whatever the block changes on `item`; nothing if it changes nothing."""
    with tracking(lambda: item_values(item)) as tracked:
        yield
    if tracked.changes:
        await record_item(
            repos,
            item,
            HistoryKind.ITEM_UPDATED,
            actor,
            tracked.changes,
            cause=cause,
            run_id=run_id,
            undoes=undoes,
            group_id=group_id,
        )


async def record_connection(
    repos: GraphRepos,
    edge: Edge,
    kind: HistoryKind,
    actor: Actor,
    changes: Changes,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> None:
    """Add an entry about a connection as it now stands."""
    if repos.history is None:
        return
    await repos.history.add(
        HistoryEntry.for_connection(
            edge, kind, actor, changes, cause=cause, run_id=run_id, undoes=undoes
        )
    )


async def record_connected(
    repos: GraphRepos,
    edge: Edge,
    actor: Actor,
    *,
    added_from: uuid.UUID | None = None,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> None:
    """Record a new connection, with its type and details as new.

    It counts as work on `added_from`, the item it was added from, not the other end.
    """
    if added_from is not None and counts_as_own_edit(cause, None):
        # Whoever owns that item: the use case has already checked the actor may
        # connect from it.
        await repos.nodes.mark_edited(
            added_from, edge.updated_at, scope=ContentFilter.everyone()
        )
    await record_connection(
        repos,
        edge,
        HistoryKind.CONNECTION_ADDED,
        actor,
        changes_between({}, connection_values(edge)),
        cause=cause,
        run_id=run_id,
        undoes=undoes,
    )


async def record_disconnected(
    repos: GraphRepos,
    edge: Edge,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> None:
    """Record a removal, keeping what the connection was so the entry still reads."""
    await record_connection(
        repos,
        edge,
        HistoryKind.CONNECTION_REMOVED,
        actor,
        changes_between(connection_values(edge), {}),
        cause=cause,
        run_id=run_id,
        undoes=undoes,
    )


@asynccontextmanager
async def recording_connection(
    repos: GraphRepos,
    edge: Edge,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> AsyncIterator[None]:
    """Record whatever the block changes on `edge`; nothing if it changes nothing."""
    with tracking(lambda: connection_values(edge)) as tracked:
        yield
    if tracked.changes:
        await record_connection(
            repos,
            edge,
            HistoryKind.CONNECTION_UPDATED,
            actor,
            tracked.changes,
            cause=cause,
            run_id=run_id,
            undoes=undoes,
        )


def _type_subject(definition: NodeType | EdgeType) -> SubjectKind:
    return (
        SubjectKind.NODE_TYPE
        if isinstance(definition, NodeType)
        else SubjectKind.EDGE_TYPE
    )


def _type_values(definition: NodeType | EdgeType) -> dict[str, Any]:
    if isinstance(definition, NodeType):
        return node_type_values(definition)
    return edge_type_values(definition)


async def record_type(
    repos: GraphRepos,
    definition: NodeType | EdgeType,
    kind: HistoryKind,
    actor: Actor,
    changes: Changes,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> None:
    """Add an entry about an item type or connection type as it now stands."""
    if repos.history is None:
        return
    await repos.history.add(
        HistoryEntry.for_type(
            definition,
            _type_subject(definition),
            kind,
            actor,
            changes,
            cause=cause,
            run_id=run_id,
            undoes=undoes,
        )
    )


async def record_type_created(
    repos: GraphRepos,
    definition: NodeType | EdgeType,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
) -> None:
    """Record a new type, with everything it holds as new."""
    await record_type(
        repos,
        definition,
        HistoryKind.TYPE_CREATED,
        actor,
        changes_between({}, _type_values(definition)),
        cause=cause,
        run_id=run_id,
    )


async def record_type_deleted(
    repos: GraphRepos,
    definition: NodeType | EdgeType,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> None:
    """Record a removal, keeping what the type was so the entry still reads.

    The `run_id` is shared with the items that lost the type, so one undo puts all back.
    """
    await record_type(
        repos,
        definition,
        HistoryKind.TYPE_DELETED,
        actor,
        changes_between(_type_values(definition), {}),
        cause=cause,
        run_id=run_id,
        undoes=undoes,
    )


async def record_type_restored(
    repos: GraphRepos,
    definition: NodeType | EdgeType,
    actor: Actor,
    *,
    run_id: uuid.UUID | None,
    undoes: uuid.UUID | None,
) -> None:
    """Record a deleted type coming back, as an undo of its deletion."""
    await record_type(
        repos,
        definition,
        HistoryKind.TYPE_CREATED,
        actor,
        changes_between({}, _type_values(definition)),
        cause=ChangeCause.UNDO,
        run_id=run_id,
        undoes=undoes,
    )


async def forget_type(repos: GraphRepos, type_id: uuid.UUID) -> None:
    """Remove a type's entries when the type is deleted for good."""
    if repos.history is not None:
        await repos.history.purge_for_subject(type_id)


@asynccontextmanager
async def recording_type(
    repos: GraphRepos,
    definition: NodeType | EdgeType,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
    undoes: uuid.UUID | None = None,
) -> AsyncIterator[None]:
    """Record whatever the block changes on the type; nothing if it changes nothing."""
    with tracking(lambda: _type_values(definition)) as tracked:
        yield
    if tracked.changes:
        await record_type(
            repos,
            definition,
            HistoryKind.TYPE_UPDATED,
            actor,
            tracked.changes,
            cause=cause,
            run_id=run_id,
            undoes=undoes,
        )
