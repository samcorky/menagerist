"""The items around one, or that a search finds, and what joins them (#752)."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application import map_connections
from app.modules.graph.application.map_connections import (
    MapConnections,
    MapConnectionsQuery,
    MapConnectionsResult,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.ports.item_covers import CoverThumbnail
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import Sequence

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
BOTH = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "text", "q": "film"}]},
}


class _Covers:
    async def thumbnails(
        self, item_ids: Sequence[uuid.UUID], _actor: object
    ) -> dict[uuid.UUID, CoverThumbnail]:
        return {item_ids[0]: CoverThumbnail(url="/thumb")}


class World:
    """An in-memory graph of the person's, and the map of it."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()

    async def items(self, *names: str) -> list[Node]:
        """Add items."""
        made = [Node.create(owner_id=ME.id, name=name) for name in names]
        for node in made:
            await self.repos.nodes.add(node)
        return made

    async def join(self, a: Node, b: Node, kind: str = "by") -> Edge:
        """Connect two items."""
        edge = Edge.create(owner_id=ME.id, source_id=a.id, target_id=b.id, type=kind)
        await self.repos.edges.add(edge)
        return edge

    async def map(
        self,
        *,
        covers: bool = False,
        **options: Any,  # noqa: ANN401
    ) -> MapConnectionsResult:
        """Ask for the map."""
        use_case = MapConnections(
            self.repos,
            InMemoryAccessGuard(),
            item_covers=_Covers() if covers else None,  # type: ignore[arg-type]
        )
        query = {"query": {"v": 1}, **options}
        return await use_case.handle(MapConnectionsQuery(**query), ME)


@pytest.fixture
def world() -> World:
    """An empty world."""
    return World()


def _names(result: MapConnectionsResult) -> dict[str, int | None]:
    return {item.node.name: item.steps for item in result.items}


async def test_it_goes_as_many_steps_as_asked(world: World) -> None:
    """Whichever way round, by the shortest way, with every connection among them."""
    a, b, c, d = await world.items("a", "b", "c", "d")
    ab, cb = await world.join(a, b), await world.join(c, b)
    ca, cd = await world.join(c, a), await world.join(c, d)
    one = await world.map(start=a.id)
    assert _names(one) == {"a": 0, "b": 1, "c": 1}
    assert [e.id for e in one.connections] == [ab.id, cb.id, ca.id]
    assert {i.node.name: i.connections for i in one.items} == {"a": 2, "b": 2, "c": 3}
    two = await world.map(start=a.id, steps=2)
    assert _names(two) == {"a": 0, "b": 1, "c": 1, "d": 2}
    assert cd.id in {e.id for e in two.connections}
    assert _names(await world.map(start=a.id, steps=3)) == _names(two)
    assert not two.truncated


async def test_the_furthest_are_left_out_at_the_limit(world: World) -> None:
    """And it says so, but not when they fit exactly."""
    a, b, c, d = await world.items("a", "b", "c", "d")
    await world.join(a, b)
    await world.join(b, c)
    await world.join(b, d)
    cut = await world.map(start=a.id, steps=2, limit=3)
    assert _names(cut) == {"a": 0, "b": 1, "c": 2}
    assert cut.truncated
    assert not (await world.map(start=a.id, steps=2, limit=4)).truncated
    full = await world.map(start=a.id, steps=2, limit=2)
    assert _names(full) == {"a": 0, "b": 1}
    assert full.truncated


async def test_the_filter_says_what_is_shown_around_the_start(world: World) -> None:
    """An item it leaves out is not gone through either; the start always shows."""
    a, film, book, far = await world.items("a", "film 1", "book", "film 2")
    await world.join(a, film)
    await world.join(a, book)
    await world.join(book, far)
    assert _names(await world.map(start=a.id, steps=3, query=BOTH)) == {
        "a": 0,
        "film 1": 1,
    }


async def test_without_a_start_it_shows_what_the_filter_finds(world: World) -> None:
    """With the connections among them, and none to anything else."""
    one, two, other = await world.items("film 1", "film 2", "book")
    edge = await world.join(one, two)
    await world.join(one, other)
    found = await world.map(query=BOTH, covers=True)
    assert _names(found) == {"film 1": None, "film 2": None}
    assert [e.id for e in found.connections] == [edge.id]
    assert list(found.covers.values()) == ["/thumb"]
    assert (await world.map(query=BOTH, limit=1)).truncated


async def test_a_filter_that_finds_nothing_is_an_empty_map(world: World) -> None:
    """No covers are looked up for it."""
    found = await world.map(query=BOTH, covers=True)
    assert (found.items, found.connections, found.covers) == ([], [], {})


async def test_connection_types_bring_their_subtypes(world: World) -> None:
    """Choosing none of them shows the start alone."""
    a, b, c, d = await world.items("a", "b", "c", "d")
    for slug, parent in (("family", None), ("parent-of", "family"), ("by", None)):
        await world.repos.edge_types.add(
            EdgeType.create(owner_id=ME.id, slug=slug, label=slug, parent=parent)
        )
    await world.join(a, b, "parent-of")
    await world.join(a, c, "family")
    await world.join(a, d, "by")
    family = await world.map(start=a.id, relationships=frozenset({"family"}))
    assert set(_names(family)) == {"a", "b", "c"}
    assert len(family.connections) == 2
    alone = await world.map(start=a.id, relationships=frozenset())
    assert _names(alone) == {"a": 0}
    assert alone.connections == []


async def test_too_many_connections_are_cut_and_said(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The items are all there, so the notice is the only sign."""
    monkeypatch.setattr(map_connections, "MAX_CONNECTIONS", 1)
    a, b = await world.items("a", "b")
    await world.join(a, b)
    assert not (await world.map(start=a.id)).truncated
    await world.join(a, b, "with")
    found = await world.map(start=a.id)
    assert (len(found.connections), found.truncated) == (1, True)


async def test_an_item_deleted_meanwhile_is_left_out(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It went between the walk and the read."""
    a, b = await world.items("a", "b")
    await world.join(a, b)
    read = world.repos.nodes.list

    async def late(**options: Any) -> list[Node]:  # noqa: ANN401
        return [node for node in await read(**options) if node.id != b.id]

    monkeypatch.setattr(world.repos.nodes, "list", late)
    found = await world.map(start=a.id, covers=True)
    assert _names(found) == {"a": 0}
    # Nor is there a connection to it, which would lead nowhere.
    assert found.connections == []


async def test_the_connections_that_lead_to_an_item_are_kept_first(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even the newest, or it would be drawn with nothing joining it to the start."""
    monkeypatch.setattr(map_connections, "MAX_CONNECTIONS", 3)
    a, b, c, d = await world.items("a", "b", "c", "d")
    for kind in ("one", "two", "three", "four"):
        await world.join(b, c, kind)
    leading = [await world.join(a, b), await world.join(c, a), await world.join(d, c)]
    found = await world.map(start=a.id, steps=2)
    assert {e.id for e in found.connections} == {e.id for e in leading}
    assert found.truncated


async def test_every_item_keeps_a_connection_when_there_is_no_start(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Or one that is well connected, but lately, would look as if it were not."""
    monkeypatch.setattr(map_connections, "MAX_CONNECTIONS", 3)
    a, b, c, d, alone = await world.items("a", "b", "c", "d", "alone")
    for kind in ("one", "two", "three", "four"):
        await world.join(a, b, kind)
    late = [await world.join(c, a), await world.join(b, d)]
    found = await world.map()
    ends = {i for e in found.connections for i in (e.source_id, e.target_id)}
    assert ends == {a.id, b.id, c.id, d.id}
    assert {e.id for e in late} <= {e.id for e in found.connections}
    assert len(found.connections) == 3
    assert found.truncated
    assert alone.id in {item.node.id for item in found.items}


async def test_a_connection_type_that_has_gone_is_said(world: World) -> None:
    """A remembered address would otherwise look like an item with no connections."""
    a, b = await world.items("a", "b")
    await world.join(a, b)
    found = await world.map(start=a.id, relationships=frozenset({"gone\x00"}))
    assert _names(found) == {"a": 0}
    [warning] = found.warnings
    assert warning.path == "relationships"
    assert "no longer exists" in warning.message


@pytest.mark.parametrize("options", [{"steps": 0}, {"steps": 4}, {"limit": 0}])
async def test_what_cannot_be_drawn_is_refused(
    world: World, options: dict[str, Any]
) -> None:
    """Steps or a limit out of range."""
    with pytest.raises(InvalidQueryError):
        await world.map(**options)


async def test_with_nothing_asked_for_everything_is_shown(world: World) -> None:
    """The most connected are kept when there is more than fits."""
    a, b, c, _alone = await world.items("a", "b", "c", "alone")
    joined = [await world.join(c, a), await world.join(c, b, "with")]
    found = await world.map()
    assert _names(found) == {"c": None, "a": None, "b": None, "alone": None}
    assert {e.id for e in found.connections} == {e.id for e in joined}
    assert not found.truncated

    few = await world.map(limit=2)
    assert _names(few) == {"c": None, "a": None}
    assert few.truncated


async def test_an_unknown_start_is_not_found(world: World) -> None:
    """Someone else's item is as unknown as one that never was."""
    theirs = Node.create(owner_id=uuid.UUID(int=2), name="theirs")
    await world.repos.nodes.add(theirs)
    with pytest.raises(NodeNotFoundError):
        await world.map(start=theirs.id)
