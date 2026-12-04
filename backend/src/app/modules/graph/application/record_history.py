"""Writing history from a use case, in the same unit of work as the change."""

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    connection_values,
    item_values,
)
from app.shared_kernel.changes import changes_between, tracking

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator

    from app.modules.graph.domain.edge import Edge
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
) -> None:
    """Add an entry about `item` as it now stands."""
    if repos.history is None:
        return
    await repos.history.add(
        HistoryEntry.for_item(item, kind, actor, changes, cause=cause, run_id=run_id)
    )


async def record_created(
    repos: GraphRepos,
    item: Node,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
) -> None:
    """Record a new item, with everything it holds as new."""
    await record_item(
        repos,
        item,
        HistoryKind.ITEM_CREATED,
        actor,
        changes_between({}, item_values(item)),
        cause=cause,
    )


@asynccontextmanager
async def recording_item(
    repos: GraphRepos,
    item: Node,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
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
) -> None:
    """Add an entry about a connection as it now stands."""
    if repos.history is None:
        return
    await repos.history.add(
        HistoryEntry.for_connection(
            edge, kind, actor, changes, cause=cause, run_id=run_id
        )
    )


async def record_connected(
    repos: GraphRepos,
    edge: Edge,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
) -> None:
    """Record a new connection, with its type and details as new."""
    await record_connection(
        repos,
        edge,
        HistoryKind.CONNECTION_ADDED,
        actor,
        changes_between({}, connection_values(edge)),
        cause=cause,
        run_id=run_id,
    )


async def record_disconnected(repos: GraphRepos, edge: Edge, actor: Actor) -> None:
    """Record a removal, keeping what the connection was so the entry still reads."""
    await record_connection(
        repos,
        edge,
        HistoryKind.CONNECTION_REMOVED,
        actor,
        changes_between(connection_values(edge), {}),
    )


@asynccontextmanager
async def recording_connection(
    repos: GraphRepos,
    edge: Edge,
    actor: Actor,
    *,
    cause: ChangeCause = ChangeCause.EDIT,
    run_id: uuid.UUID | None = None,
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
        )
