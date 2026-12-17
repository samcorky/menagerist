"""`EdgeRepository.search` and `search_count`: both adapters, the same scenarios.

The in-memory adapter is the reference; the Postgres one must agree with it.
"""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest

from app.modules.graph.adapters.persistence.edge_repository import (
    SqlAlchemyEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import (
    Cursor,
    FieldKey,
    RelationshipInfo,
    ResolvedQuery,
    parse_query,
)
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.edge_repository import EdgeRepository
    from app.modules.graph.ports.node_repository import NodeRepository

ALICE = uuid.UUID(int=101)
BOB = uuid.UUID(int=102)
A = ContentFilter.of(ALICE)

KINDS: dict[FieldKey, str] = {
    ("worked-on", "credit", None): "text",
    ("worked-on", "years", None): "number",
    ("worked-on", "where", None): "location",
    ("signed", "note", None): "text",
}
RELATIONSHIPS = {
    "worked-on": RelationshipInfo(
        slug="worked-on",
        directional=True,
        subtypes=(RelationshipInfo(slug="directed", directional=True),),
    ),
    "signed": RelationshipInfo(slug="signed", directional=True),
}


class _Repos(NamedTuple):
    edges: EdgeRepository
    nodes: NodeRepository


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repos(request: pytest.FixtureRequest) -> _Repos:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        nodes = InMemoryNodeRepository()
        return _Repos(InMemoryEdgeRepository(name_of=nodes.name_of), nodes)
    session = request.getfixturevalue("db_session")
    return _Repos(SqlAlchemyEdgeRepository(session), SqlAlchemyNodeRepository(session))


async def _edge(
    repos: _Repos,
    type: str,
    owner: uuid.UUID = ALICE,
    *,
    names: tuple[str, str] = ("Item", "Item"),
    **attributes: Any,  # noqa: ANN401
) -> Edge:
    ends = [Node.create(owner_id=owner, name=name) for name in names]
    for end in ends:
        await repos.nodes.add(end)
    edge = Edge.create(
        owner_id=owner,
        source_id=ends[0].id,
        target_id=ends[1].id,
        type=type,
        attributes=attributes,
    )
    await repos.edges.add(edge)
    return edge


def _resolved(where: list[dict[str, Any]], sort: list[dict[str, Any]]) -> ResolvedQuery:
    tree = {"op": "and", "children": where} if where else None
    return ResolvedQuery(
        query=parse_query({"v": 1, "where": tree, "sort": sort}),
        field_kinds={},
        search_exclusions={},
        today=date(2026, 12, 17),
        detail_kinds=KINDS,
        relationships=RELATIONSHIPS,
    )


def _field(type: str, key: str, op: str, value: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"kind": "field", "type": type, "key": key, "op": op, "value": value}


async def _ids(repos: _Repos, resolved: ResolvedQuery) -> list[uuid.UUID]:
    hits = await repos.edges.search(scope=A, resolved=resolved, after=None, limit=50)
    return [hit.edge.id for hit in hits]


async def test_a_field_counts_only_on_connections_of_its_type_and_subtypes(
    repos: _Repos,
) -> None:
    """A field named on one connection type does not match another's."""
    worked = await _edge(repos, "worked-on", credit="Story")
    directed = await _edge(repos, "directed", credit="Story")
    await _edge(repos, "signed", credit="Story", note="Story")
    resolved = _resolved([_field("worked-on", "credit", "~", "story")], [])
    assert sorted(await _ids(repos, resolved)) == sorted([worked.id, directed.id])
    assert await repos.edges.search_count(scope=A, resolved=resolved) == 2
    assert await repos.edges.search_count(scope=A, resolved=resolved, limit=1) == 1


async def test_search_keeps_to_the_scope(repos: _Repos) -> None:
    """Another person's connections never match, however they are filtered."""
    mine = await _edge(repos, "worked-on", credit="Story")
    await _edge(repos, "worked-on", BOB, credit="Story")
    resolved = _resolved([_field("worked-on", "credit", "~", "story")], [])
    assert await _ids(repos, resolved) == [mine.id]


async def test_search_by_place(repos: _Repos) -> None:
    """A place condition reads the connection's own location field."""
    here = await _edge(repos, "worked-on", where={"lat": 50.5, "lon": -5.25})
    await _edge(repos, "worked-on", where={"lat": 10.0, "lon": 10.0})
    await _edge(repos, "worked-on")
    near = {"lat": 50.5, "lon": -5.25, "radius_m": 1000}
    resolved = _resolved([_field("worked-on", "where", "near", near)], [])
    assert await _ids(repos, resolved) == [here.id]


async def test_sort_by_a_field_puts_empty_values_last_and_pages(
    repos: _Repos,
) -> None:
    """Edges sort by a field, a missing value last, resumed from a cursor."""
    two = await _edge(repos, "worked-on", years=2)
    nine = await _edge(repos, "worked-on", years=9)
    none = await _edge(repos, "worked-on")
    resolved = _resolved(
        [],
        [{"by": "field", "type": "worked-on", "key": "years", "dir": "desc"}],
    )
    hits = await repos.edges.search(scope=A, resolved=resolved, after=None, limit=2)
    assert [h.edge.id for h in hits] == [nine.id, two.id]
    last = hits[-1]
    rest = await repos.edges.search(
        scope=A,
        resolved=resolved,
        after=Cursor(sort_values=last.sort_values, id=last.edge.id),
        limit=5,
    )
    assert [h.edge.id for h in rest] == [none.id]


async def test_sort_by_when_added(repos: _Repos) -> None:
    """Edges sort by when they were added, newest first."""
    first = await _edge(repos, "worked-on")
    second = await _edge(repos, "worked-on")
    resolved = _resolved([], [{"by": "created", "dir": "desc"}])
    assert await _ids(repos, resolved) == [second.id, first.id]


async def test_text_reads_the_type_the_details_and_the_end_items(repos: _Repos) -> None:
    """A word matches the type slug, any text in the details or an end item's name."""
    by_type = await _edge(repos, "signed")
    by_detail = await _edge(repos, "worked-on", credit="Signature")
    by_end = await _edge(repos, "worked-on", names=("Signalman", "Item"))
    await _edge(repos, "worked-on", credit="Story")
    resolved = _resolved([{"kind": "text", "q": "sign"}], [])
    assert sorted(await _ids(repos, resolved)) == sorted(
        [by_type.id, by_detail.id, by_end.id]
    )


async def test_type_keeps_or_drops_a_connection_type_and_its_subtypes(
    repos: _Repos,
) -> None:
    """Naming a connection type covers its subtypes; none drops them."""
    worked = await _edge(repos, "worked-on")
    directed = await _edge(repos, "directed")
    signed = await _edge(repos, "signed")
    anything = _resolved([{"kind": "type", "mode": "any"}], [])
    assert len(await _ids(repos, anything)) == 3
    only = _resolved([{"kind": "type", "mode": "any", "in": ["worked-on"]}], [])
    assert sorted(await _ids(repos, only)) == sorted([worked.id, directed.id])
    other = _resolved([{"kind": "type", "mode": "none", "in": ["worked-on"]}], [])
    assert await _ids(repos, other) == [signed.id]
    nothing = _resolved([{"kind": "type", "mode": "none"}], [])
    assert await _ids(repos, nothing) == []


async def test_text_and_type_combine_with_a_field_in_a_group(repos: _Repos) -> None:
    """The page's own search and type narrow a field filter, as on the item list."""
    keep = await _edge(repos, "worked-on", credit="Story", years=3)
    await _edge(repos, "worked-on", credit="Story", years=1)
    await _edge(repos, "signed", note="Story")
    resolved = _resolved(
        [
            _field("worked-on", "years", ">=", 2),
            {"kind": "text", "q": "story"},
            {"kind": "type", "mode": "any", "in": ["worked-on"]},
        ],
        [],
    )
    assert await _ids(repos, resolved) == [keep.id]


async def test_search_can_keep_to_one_items_connections(repos: _Repos) -> None:
    """With an item, only connections to or from it are searched and counted."""
    item = Node.create(owner_id=ALICE, name="Hub")
    other = Node.create(owner_id=ALICE, name="Other")
    for node in (item, other):
        await repos.nodes.add(node)
    mine = Edge.create(
        owner_id=ALICE, source_id=other.id, target_id=item.id, type="worked-on"
    )
    await repos.edges.add(mine)
    await _edge(repos, "worked-on")
    resolved = _resolved([], [])
    hits = await repos.edges.search(
        scope=A, resolved=resolved, after=None, limit=10, node_id=item.id
    )
    assert [h.edge.id for h in hits] == [mine.id]
    assert (
        await repos.edges.search_count(scope=A, resolved=resolved, node_id=item.id) == 1
    )
