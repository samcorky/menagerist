import uuid
from datetime import date
from typing import Any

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
from app.modules.graph.application.search_edges import SearchEdges, SearchEdgesQuery
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

OWNER = uuid.UUID(int=1)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "credit": {"type": "string", "x-menagerist": {"kind": "text"}},
        "years": {"type": "number", "x-menagerist": {"kind": "number"}},
    },
}


async def _setup(count: int = 5, **options: Any) -> SearchEdges:  # noqa: ANN401
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER,
            slug="worked-on",
            label="Worked on",
            attributes_schema=SCHEMA,
        )
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER, slug="directed", label="Directed", parent="worked-on"
        )
    )
    for index in range(count):
        ends = [Node.create(owner_id=OWNER, name=f"Item {index}{n}") for n in "ab"]
        for end in ends:
            await repos.nodes.add(end)
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=ends[0].id,
                target_id=ends[1].id,
                type="directed" if index == 4 else "worked-on",
                attributes={"years": index, "credit": f"Credit {index}"},
            )
        )
    return SearchEdges(
        repos, InMemoryAccessGuard(), today=lambda: date(2026, 12, 17), **options
    )


def _years(op: str, value: int) -> dict[str, Any]:
    return {
        "kind": "field",
        "type": "worked-on",
        "key": "years",
        "op": op,
        "value": value,
    }


def _body(*children: dict[str, Any], **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    where = {"op": "and", "children": list(children)} if children else None
    return {"v": 1, "where": where, **extra}


async def _search(use_case: SearchEdges, body: dict[str, Any], **extra: Any) -> Any:  # noqa: ANN401
    return await use_case.handle(SearchEdgesQuery(query=body, **extra), SYSTEM_ACTOR)


async def test_returns_matches_and_total_with_subtypes_included() -> None:
    """SearchEdges: a parent's field matches its subtypes' connections too."""
    result = await _search(await _setup(), _body(_years(">=", 3)))
    assert sorted(e.attributes["years"] for e in result.edges) == [3, 4]
    assert result.total == 2
    assert result.next_cursor is None
    assert result.warnings == []


async def test_pages_with_a_cursor() -> None:
    """SearchEdges: pages by the sort values and resumes after the last row."""
    use_case = await _setup()
    body = _body(
        sort=[{"by": "field", "type": "worked-on", "key": "years", "dir": "desc"}]
    )
    first = await _search(use_case, body, limit=2)
    assert [e.attributes["years"] for e in first.edges] == [4, 3]
    assert first.total == 5
    second = await _search(use_case, body, limit=2, cursor=first.next_cursor)
    assert [e.attributes["years"] for e in second.edges] == [2, 1]
    last = await _search(use_case, body, limit=2, cursor=second.next_cursor)
    assert [e.attributes["years"] for e in last.edges] == [0]
    assert last.next_cursor is None


async def test_the_total_is_capped() -> None:
    """SearchEdges: the total stops at the cap and says so."""
    result = await _search(await _setup(total_cap=3), _body())
    assert (result.total, result.total_capped) == (3, True)


async def test_a_removed_field_matches_nothing_and_warns() -> None:
    """SearchEdges: a field the type no longer has is reported, not an error."""
    gone = {**_years("=", 1), "key": "gone"}
    result = await _search(await _setup(), _body(gone))
    assert result.edges == []
    assert [w.path for w in result.warnings] == ["where.children[0]"]


@pytest.mark.parametrize(
    "body",
    [
        _body({"kind": "favourite", "value": True}),
        _body(
            {
                "kind": "field",
                "field_kind": "number",
                "key": "years",
                "op": "=",
                "value": 1,
            }
        ),
        _body(sort=[{"by": "name"}]),
    ],
)
async def test_only_a_connections_own_fields_can_be_asked_about(
    body: dict[str, Any],
) -> None:
    """SearchEdges: conditions and sorts that are not about a connection's fields."""
    with pytest.raises(InvalidQueryError):
        await _search(await _setup(), body)


@pytest.mark.parametrize("limit", [0, 201])
async def test_the_limit_is_bounded(limit: int) -> None:
    """SearchEdges: a limit outside 1 to 200 is refused."""
    with pytest.raises(InvalidQueryError) as caught:
        await _search(await _setup(), _body(), limit=limit)
    assert caught.value.path == "limit"


async def test_a_cursor_of_the_wrong_type_is_refused() -> None:
    """SearchEdges: a cursor whose values do not fit the sort is refused."""
    use_case = await _setup()
    body = _body(sort=[{"by": "created"}])
    first = await _search(use_case, body, limit=1)
    other = _body(
        sort=[{"by": "field", "type": "worked-on", "key": "credit", "dir": "asc"}]
    )
    with pytest.raises(InvalidQueryError) as caught:
        await _search(use_case, other, limit=1, cursor=first.next_cursor)
    assert caught.value.path == "cursor"


async def test_text_and_type_narrow_the_fields() -> None:
    """SearchEdges: the page's search words and type join a field filter."""
    body = _body(
        _years(">=", 3),
        {"kind": "text", "q": "credit 4"},
        {"kind": "type", "mode": "any", "in": ["directed"]},
    )
    result = await _search(await _setup(), body)
    assert [e.attributes["years"] for e in result.edges] == [4]
