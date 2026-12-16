"""Listing, restoring and purging removed connections."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    create_in_memory_graph_uow,
)
from app.modules.graph.application.list_deleted_edges import (
    ListDeletedEdges,
    ListDeletedEdgesQuery,
)
from app.modules.graph.application.purge_deleted_edge import (
    PurgeDeletedEdge,
    PurgeDeletedEdgeCommand,
)
from app.modules.graph.application.restore_edge import RestoreEdge, RestoreEdgeCommand
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import (
    ConnectionEndMissingError,
    EdgeNotFoundError,
    EdgeTypeDeletedError,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import Collection

ME = Actor(id=uuid.UUID(int=1))


@dataclass
class World:
    """The repositories, the two items and the removed connection."""

    uow: GraphUnitOfWork
    repos: GraphRepos
    film: Node
    shop: Node
    edge: Edge
    edge_type: EdgeType


async def _world() -> World:
    """A removed "bought from" connection, with a price, between two items."""
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    uow = create_in_memory_graph_uow(repos)
    film = Node.create(owner_id=ME.id, name="Alien")
    shop = Node.create(owner_id=ME.id, name="Corner shop")
    edge_type = EdgeType.create(owner_id=ME.id, slug="bought-from", label="Bought from")
    edge = Edge.create(
        owner_id=ME.id,
        source_id=film.id,
        target_id=shop.id,
        type="bought-from",
        attributes={"price": 4},
    )
    edge.soft_delete()
    await repos.nodes.add(film)
    await repos.nodes.add(shop)
    await repos.edge_types.add(edge_type)
    await repos.edges.add(edge)
    return World(uow, repos, film, shop, edge, edge_type)


def _list(world: World) -> ListDeletedEdges:
    return ListDeletedEdges(world.repos, InMemoryAccessGuard())


def _restore(world: World) -> RestoreEdge:
    return RestoreEdge(world.uow, InMemoryAccessGuard())


async def test_lists_a_removed_connection_with_both_items() -> None:
    """A deleted item is still named; one that is gone is not."""
    world = await _world()
    world.shop.soft_delete()

    [found] = (await _list(world).handle(ListDeletedEdgesQuery(), ME)).items

    assert (found.source.name, found.source.deleted) == ("Alien", False)
    assert (found.target.name, found.target.deleted) == ("Corner shop", True)

    await world.repos.nodes.purge(world.shop.id)
    [found] = (await _list(world).handle(ListDeletedEdgesQuery(), ME)).items
    assert (found.target.name, found.target.deleted) == (None, True)


async def test_restores_a_connection_with_its_details() -> None:
    """It leaves the removed list and is live again."""
    world = await _world()

    command = RestoreEdgeCommand(edge_id=world.edge.id)

    restored = await _restore(world).handle(command, ME)

    assert (restored.is_deleted, restored.attributes) == (False, {"price": 4})
    assert (await _list(world).handle(ListDeletedEdgesQuery(), ME)).items == []


@pytest.mark.parametrize(
    ("gone", "message"),
    [("deleted", "Restore the item 'Corner shop' first"), ("purged", "no longer")],
)
async def test_will_not_restore_to_a_missing_item(gone: str, message: str) -> None:
    """A connection needs both its items."""
    world = await _world()
    if gone == "deleted":
        world.shop.soft_delete()
    else:
        await world.repos.nodes.purge(world.shop.id)

    with pytest.raises(ConnectionEndMissingError, match=message):
        await _restore(world).handle(RestoreEdgeCommand(edge_id=world.edge.id), ME)


async def test_will_not_restore_without_its_connection_type() -> None:
    """The type has to exist again first."""
    world = await _world()
    world.edge_type.soft_delete()

    with pytest.raises(EdgeTypeDeletedError, match="bought-from"):
        await _restore(world).handle(RestoreEdgeCommand(edge_id=world.edge.id), ME)


class _Dependents:
    """Records the connections whose attachments were purged."""

    def __init__(self) -> None:
        self.purged_edges: list[uuid.UUID] = []

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        raise AssertionError(item_id)

    async def purge_for_edges(self, edge_ids: Collection[uuid.UUID]) -> None:
        self.purged_edges.extend(edge_ids)


async def test_purges_a_removed_connection_once() -> None:
    """After that there is nothing to purge or restore, and its files went too."""
    world = await _world()
    dependents = _Dependents()
    purge = PurgeDeletedEdge(world.uow, InMemoryAccessGuard(), dependents)
    command = PurgeDeletedEdgeCommand(edge_id=world.edge.id)

    await purge.handle(command, ME)

    assert dependents.purged_edges == [world.edge.id]

    with pytest.raises(EdgeNotFoundError):
        await purge.handle(command, ME)
    with pytest.raises(EdgeNotFoundError):
        await _restore(world).handle(RestoreEdgeCommand(edge_id=world.edge.id), ME)
