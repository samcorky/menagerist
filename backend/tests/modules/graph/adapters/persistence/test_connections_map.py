"""Both adapters find an item's neighbours, and what joins them, the same way."""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import ResolvedQuery, parse_query
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER, OTHER = uuid.UUID(int=402), uuid.UUID(int=403)
SCOPE = ContentFilter(user_id=OWNER)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repos(request: pytest.FixtureRequest) -> GraphRepos:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        return build_in_memory_graph_repos()
    return build_graph_repos(request.getfixturevalue("db_session"))


async def _item(repos: GraphRepos, name: str, owner: uuid.UUID = OWNER) -> Node:
    node = Node.create(owner_id=owner, name=name)
    await repos.nodes.add(node)
    return node


async def _join(
    repos: GraphRepos, a: Node, b: Node, kind: str = "by", owner: uuid.UUID = OWNER
) -> Edge:
    edge = Edge.create(owner_id=owner, source_id=a.id, target_id=b.id, type=kind)
    await repos.edges.add(edge)
    return edge


def _query(text: str | None = None) -> ResolvedQuery:
    raw: dict[str, Any] = {"v": 1}
    if text:
        raw["where"] = {"op": "and", "children": [{"kind": "text", "q": text}]}
    return ResolvedQuery(
        query=parse_query(raw),
        field_kinds={},
        search_exclusions={},
        today=date(2026, 12, 26),
    )


async def _near(repos: GraphRepos, *of: Node, **options: Any) -> list[uuid.UUID]:  # noqa: ANN401
    settings: dict[str, Any] = {
        "resolved": _query(),
        "exclude_ids": [],
        "limit": 10,
        **options,
    }
    return await repos.nodes.neighbours([n.id for n in of], scope=SCOPE, **settings)


async def test_neighbours_are_found_either_way_round_once_each(
    repos: GraphRepos,
) -> None:
    """Two connections to one item, or from two items, name it once, by id."""
    a, b, c, d = [await _item(repos, name) for name in "abcd"]
    await _join(repos, a, b)
    await _join(repos, a, b, "with")
    await _join(repos, c, a)
    await _join(repos, c, d)
    assert await _near(repos, a) == [b.id, c.id]
    assert await _near(repos, a, limit=1) == [b.id]
    assert await _near(repos, a, exclude_ids=[b.id]) == [c.id]
    assert await _near(repos, b, d) == [a.id, c.id]
    assert await _near(repos) == []


async def test_neighbours_keep_to_the_types_and_the_query(repos: GraphRepos) -> None:
    """No types at all finds nothing."""
    a, film, book = [await _item(repos, n) for n in ("a", "film", "book")]
    await _join(repos, a, film, "by")
    await _join(repos, a, book, "with")
    assert await _near(repos, a, relationships={"with"}) == [book.id]
    assert await _near(repos, a, relationships=set()) == []
    assert await _near(repos, a, resolved=_query("film")) == [film.id]


async def test_deleted_and_foreign_things_are_never_neighbours(
    repos: GraphRepos,
) -> None:
    """Nor counted, whichever of the item and the connection it is."""
    a, gone, cut, theirs = [
        await _item(repos, name, owner)
        for name, owner in (("a", OWNER), ("g", OWNER), ("c", OWNER), ("t", OTHER))
    ]
    await _join(repos, a, gone)
    await _join(repos, a, theirs)
    edge = await _join(repos, a, cut)
    foreign = await _item(repos, "f")
    await _join(repos, a, foreign, owner=OTHER)
    edge.soft_delete()
    await repos.edges.save(edge)
    gone.soft_delete()
    await repos.nodes.save(gone)
    assert await _near(repos, a) == []
    assert await repos.nodes.connection_counts([a.id], scope=SCOPE) == {}


async def test_connections_are_counted_for_each_item(repos: GraphRepos) -> None:
    """Every live one, from either end; an item with none is left out."""
    a, b, c = [await _item(repos, name) for name in "abc"]
    await _join(repos, a, b)
    await _join(repos, b, a, "with")
    counts = await repos.nodes.connection_counts([a.id, b.id, c.id], scope=SCOPE)
    assert counts == {a.id: 2, b.id: 2}


async def test_the_most_connected_come_first(repos: GraphRepos) -> None:
    """Then by id, down to those with none; only what is live and theirs counts."""
    a, b, c, d = [await _item(repos, name) for name in "abcd"]
    gone, theirs = await _item(repos, "gone"), await _item(repos, "t", OTHER)
    await _join(repos, c, d)
    await _join(repos, d, a, "with")
    for _ in range(3):
        await _join(repos, b, gone)
        await _join(repos, b, theirs)
        await _join(repos, b, a, owner=OTHER)
    gone.soft_delete()
    await repos.nodes.save(gone)

    async def most(**options: Any) -> list[uuid.UUID]:  # noqa: ANN401
        return await repos.nodes.most_connected(scope=SCOPE, **{"limit": 9, **options})

    assert await most() == [d.id, a.id, c.id, b.id]
    assert await most(limit=1) == [d.id]
    assert await most(relationships={"by"}) == [c.id, d.id, a.id, b.id]


async def test_only_connections_with_both_ends_there_are_between(
    repos: GraphRepos,
) -> None:
    """In id order, up to the limit, and of the types asked for."""
    a, b, c = [await _item(repos, name) for name in "abc"]
    first, second = await _join(repos, a, b), await _join(repos, b, a, "with")
    await _join(repos, b, c)
    await _join(repos, a, b, owner=OTHER)
    ids = [a.id, b.id]

    async def between(**options: Any) -> list[uuid.UUID]:  # noqa: ANN401
        found = await repos.edges.between(ids, scope=SCOPE, **{"limit": 9, **options})
        return [edge.id for edge in found]

    assert await between() == [first.id, second.id]
    assert await between(limit=1) == [first.id]
    assert await between(relationships={"with"}) == [second.id]
    third = await _join(repos, c, a)
    assert (await between(other_ends=[c.id]))[-1:] == [third.id]
