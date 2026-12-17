"""The bridge to graph connections for a collection of them, over in-memory repos."""

import uuid
from datetime import date
from typing import Any

import pytest

from app.entrypoints.api.shared.bridges.collection_connections import (
    GraphConnectionLookup,
)
from app.modules.collections.domain.errors import InvalidDefinitionError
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
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.content_filter import ContentFilter

ME = uuid.UUID(int=1)
THEM = uuid.UUID(int=2)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"years": {"type": "number", "x-menagerist": {"kind": "number"}}},
}


def _at_least(years: int) -> dict[str, Any]:
    cond = {
        "kind": "field",
        "type": "stars",
        "key": "years",
        "op": ">=",
        "value": years,
    }
    return {"v": 1, "where": {"op": "and", "children": [cond]}}


async def _lookup() -> GraphConnectionLookup:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    for owner in (ME, THEM):
        await repos.edge_types.add(
            EdgeType.create(
                owner_id=owner, slug="stars", label="Stars", attributes_schema=SCHEMA
            )
        )
    for owner, years in ((ME, 1), (ME, 3), (THEM, 5)):
        ends = [Node.create(owner_id=owner, name=f"End {years}{n}") for n in "ab"]
        for end in ends:
            await repos.nodes.add(end)
        await repos.edges.add(
            Edge.create(
                owner_id=owner,
                source_id=ends[0].id,
                target_id=ends[1].id,
                type="stars",
                attributes={"years": years},
            )
        )
    return GraphConnectionLookup(repos, today=lambda: date(2026, 12, 17))


async def test_count_is_in_the_callers_scope() -> None:
    """Another owner's connections are never counted."""
    lookup = await _lookup()

    assert await lookup.count_matching(_at_least(1), ContentFilter.of(ME), cap=10) == (
        2,
        False,
    )
    assert await lookup.count_matching(
        _at_least(1), ContentFilter.of(THEM), cap=10
    ) == (1, False)


async def test_count_stops_at_the_cap_or_does_not() -> None:
    """A cap says so; none counts every match."""
    lookup = await _lookup()

    assert await lookup.count_matching(_at_least(1), ContentFilter.of(ME), cap=1) == (
        1,
        True,
    )
    assert await lookup.count_matching(
        _at_least(1), ContentFilter.of(ME), cap=None
    ) == (2, False)


async def test_a_search_that_cannot_be_read_counts_nothing() -> None:
    """A stored search that no longer parses matches nothing, not an error."""
    lookup = await _lookup()

    assert await lookup.count_matching(
        {"v": 1, "where": "nope"}, ContentFilter.of(ME), cap=10
    ) == (0, False)


async def test_check_warns_about_a_removed_field_and_refuses_a_bad_search() -> None:
    """The warnings come back as definition warnings; a bad one raises with a path."""
    lookup = await _lookup()
    gone = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [
                {
                    "kind": "field",
                    "type": "stars",
                    "key": "removed",
                    "op": "=",
                    "value": 1,
                }
            ],
        },
    }

    assert await lookup.check(_at_least(1), ContentFilter.of(ME)) == []
    assert len(await lookup.check(gone, ContentFilter.of(ME))) == 1
    with pytest.raises(InvalidDefinitionError) as raised:
        await lookup.check(
            {"v": 1, "where": {"op": "and", "children": [{"kind": "name"}]}},
            ContentFilter.of(ME),
        )
    assert raised.value.path
