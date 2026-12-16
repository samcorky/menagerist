"""ListNodes with `connections`: a text search that also reads connection text."""

import uuid

import pytest

from app.modules.graph.adapters.persistence.in_memory_collection_members import (
    InMemoryCollectionMembers,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_nodes import ListNodes, ListNodesQuery, NodeSort
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.paging import SortBy

OWNER = uuid.UUID(int=1)
AS_OWNER = Actor(id=OWNER, roles=frozenset({"member"}))


class World:
    """A poster whose connection says "signed", a lamp, a shop and a collection."""

    def __init__(self) -> None:
        self.provider = InMemoryExternalConditions()
        self.repos = build_in_memory_graph_repos(
            external=self.provider, definitions=self.provider
        )
        self.members = InMemoryCollectionMembers()
        self.use_case = ListNodes(self.repos, InMemoryAccessGuard(), self.members)
        self.collection = uuid.uuid7()

    async def setup(self) -> None:
        """Seed the items, one connection and a collection holding the lamp."""
        self.ids: dict[str, uuid.UUID] = {}
        for name in ("poster", "lamp", "shop"):
            node = Node.create(owner_id=OWNER, name=name, type="thing")
            await self.repos.nodes.add(node)
            self.ids[name] = node.id
        await self.repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=self.ids["poster"],
                target_id=self.ids["shop"],
                type="bought-from",
                attributes={"note": "Signed copy"},
            )
        )
        self.members.add_collection(
            self.collection, {self.ids["poster"]}, owner_id=OWNER
        )
        self.provider.add_collection(
            self.collection, owner_id=OWNER, members={self.ids["poster"]}
        )

    async def names(self, **kwargs: object) -> set[str]:
        """The names a list of this search gives."""
        query = ListNodesQuery(**kwargs)  # type: ignore[arg-type]
        result = await self.use_case.handle(query, AS_OWNER)
        return {item.name for item in result.items}


@pytest.fixture
async def world() -> World:
    """A seeded world."""
    w = World()
    await w.setup()
    return w


async def test_text_on_a_connection_is_not_found_unless_asked(world: World) -> None:
    """The plain list reads the items' own text only."""
    assert await world.names(q="signed") == set()


async def test_text_on_a_connection_finds_both_its_ends(world: World) -> None:
    """The poster and the shop it was bought from both have the connection."""
    assert await world.names(q="signed", connections=True) == {"poster", "shop"}


async def test_connection_text_search_counts_and_totals(world: World) -> None:
    """The total and the exact count agree with the list."""
    query = ListNodesQuery(q="signed", connections=True)
    result = await world.use_case.handle(query, AS_OWNER)
    assert result.total == 2
    assert await world.use_case.count_exact(query, world.use_case.scope(AS_OWNER)) == 2


async def test_connection_text_search_stays_inside_a_collection(world: World) -> None:
    """Only the collection's own items are listed."""
    names = await world.names(q="signed", connections=True, collection=world.collection)
    assert names == {"poster"}


async def test_a_sort_the_engine_lacks_keeps_the_plain_list(world: World) -> None:
    """The plain list sorts by more keys, so it answers, without connection text."""
    names = await world.names(q="signed", connections=True, sort=NodeSort.TYPE)
    assert names == set()


async def test_a_list_by_ids_or_second_sort_keeps_the_plain_list(
    world: World,
) -> None:
    """Asking for ids or several sort keys is not answered by the engine."""
    by_ids = await world.names(
        q="signed", connections=True, ids=frozenset({world.ids["poster"]})
    )
    then = await world.names(
        q="signed", connections=True, then_by=(SortBy(key=NodeSort.TYPE),)
    )
    assert by_ids == set()
    assert then == set()


async def test_each_end_says_which_connection_held_the_text(world: World) -> None:
    """The poster names the shop and the shop names the poster."""
    result = await world.use_case.handle(
        ListNodesQuery(q="signed", connections=True), AS_OWNER
    )

    said = {
        item.name: (m.item, m.text)
        for item in result.items
        if (m := result.connection_matches.get(item.id))
    }

    assert said == {
        "poster": ("shop", "Signed copy"),
        "shop": ("poster", "Signed copy"),
    }


async def test_an_item_whose_own_name_matches_needs_no_connection(world: World) -> None:
    """The name is reason enough; the other end still names the connection."""
    result = await world.use_case.handle(
        ListNodesQuery(q="poster", connections=True), AS_OWNER
    )

    assert world.ids["poster"] not in result.connection_matches


async def test_a_list_not_reading_connections_names_none(world: World) -> None:
    """Without `connections` there is nothing to say."""
    result = await world.use_case.handle(ListNodesQuery(q="poster"), AS_OWNER)

    assert result.connection_matches == {}


async def test_a_smart_list_names_the_connection_too(world: World) -> None:
    """A search inside a collection says it as well."""
    result = await world.use_case.handle(
        ListNodesQuery(q="signed", connections=True, collection=world.collection),
        AS_OWNER,
    )

    assert [m.item for m in result.connection_matches.values()] == ["shop"]
