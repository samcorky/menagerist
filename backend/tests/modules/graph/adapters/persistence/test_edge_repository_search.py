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
    **attributes: Any,  # noqa: ANN401
) -> Edge:
    ends = [Node.create(owner_id=owner, name="Item") for _ in range(2)]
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
