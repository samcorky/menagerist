"""An undo runs in two transactions over real connections, and still records (#1328)."""

import uuid
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.graph.adapters.persistence.models import HistoryEntryModel, NodeModel
from app.modules.graph.adapters.persistence.unit_of_work import create_graph_uow
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_item_change import (
    UndoItemChange,
    UndoItemChangeCommand,
)
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.history import ChangeCause
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

PERSON = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))


@pytest_asyncio.fixture
async def factory(
    postgres_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Committing sessions over real connections; removes what the test adds."""
    engine = create_async_engine(postgres_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sessions
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(HistoryEntryModel))
            await session.execute(delete(NodeModel))
        await engine.dispose()


async def test_an_undo_is_recorded_naming_the_entry_it_puts_back(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """The planning transaction ends before the update's begins."""
    guard = get_access_guard()
    uow = create_graph_uow(factory)
    update = UpdateNode(uow, guard)
    item = await CreateNode(uow, guard).handle(CreateNodeCommand(name="Alien"), PERSON)
    await update.handle(UpdateNodeCommand(node_id=item.id, name="Aliens"), PERSON)
    async with uow as repos:
        assert repos.history is not None
        changed = (
            await repos.history.list_for_item(item.id, scope=ContentFilter.everyone())
        )[0]

    undoer = EntryUndoer(
        uow,
        guard,
        update_node=update,
        update_edge=UpdateEdge(uow, guard),
        delete_edge=DeleteEdge(uow, guard),
        restore_node=RestoreNode(uow, guard),
        restore_edge=RestoreEdge(uow, guard),
        restore_node_type=RestoreNodeType(uow, guard),
        restore_edge_type=RestoreEdgeType(uow, guard),
    )
    outcome = await UndoItemChange(uow, guard, undoer).handle(
        UndoItemChangeCommand(item_id=item.id, entry_id=changed.id), PERSON
    )

    assert outcome.restored == ("name",)
    async with uow as repos:
        assert repos.history is not None
        newest = (
            await repos.history.list_for_item(item.id, scope=ContentFilter.everyone())
        )[0]
        stored = await repos.nodes.get(item.id, scope=ContentFilter.everyone())
    assert (newest.cause, newest.undoes) == (ChangeCause.UNDO, changed.id)
    assert stored is not None
    assert stored.name == "Alien"
