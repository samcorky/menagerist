"""Location conditions give the shared contract's answers from both adapters."""

import json
import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.application.query_resolution import resolve_fields
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import Cursor, ResolvedQuery, parse_query
from app.platform.shared_data import shared_data_path
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.graph.ports.node_repository import NodeRepository

OWNER = uuid.UUID(int=301)
CONTRACT = json.loads(
    shared_data_path("contracts/location-distance.json").read_text("utf-8")
)
SCHEMAS: dict[str, dict[str, Any]] = {
    "gig": {
        "type": "object",
        "properties": {
            "where": {"type": "object", "x-menagerist": {"kind": "location"}},
            "stops": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "at": {
                            "type": "object",
                            "x-menagerist": {"kind": "location"},
                        }
                    },
                },
                "x-menagerist": {"kind": "group"},
            },
        },
    },
}


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> NodeRepository:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        return InMemoryNodeRepository()
    return SqlAlchemyNodeRepository(request.getfixturevalue("db_session"))


def _point(lat: float, lon: float) -> dict[str, float]:
    return {"lat": lat, "lon": lon}


async def _add(repo: NodeRepository, name: str, attributes: dict[str, Any]) -> None:
    await repo.add(
        Node.create(owner_id=OWNER, name=name, type="gig", attributes=attributes)
    )


async def _names(
    repo: NodeRepository,
    op: str,
    value: Mapping[str, float] | None = None,
    *,
    key: str = "where",
    sub_key: str | None = None,
) -> set[str]:
    condition: dict[str, Any] = {"kind": "field", "type": "gig", "key": key, "op": op}
    if value is not None:
        condition["value"] = value
    if sub_key is not None:
        condition["sub_key"] = sub_key
    query = parse_query({"v": 1, "where": {"op": "and", "children": [condition]}})
    resolution = resolve_fields(query, SCHEMAS)
    resolved = ResolvedQuery(
        query=query,
        field_kinds=resolution.kinds,
        search_exclusions={},
        today=date(2026, 10, 14),
        stale=resolution.stale,
    )
    hits = await repo.search(
        scope=ContentFilter.of(OWNER), resolved=resolved, after=None, limit=50
    )
    return {hit.node.name for hit in hits}


@pytest.mark.parametrize("case", CONTRACT["near"], ids=lambda c: c["name"])
async def test_near_agrees_with_the_contract(
    repository: NodeRepository, case: dict[str, Any]
) -> None:
    """Each contract point is found, or not, as it says."""
    await _add(repository, "there", {"where": _point(*case["point"])})
    lat, lon = case["centre"]

    found = await _names(
        repository, "near", {"lat": lat, "lon": lon, "radius_m": case["radius_m"]}
    )

    assert found == ({"there"} if case["expected"] else set())


@pytest.mark.parametrize("case", CONTRACT["boxes"], ids=lambda c: c["name"])
async def test_within_agrees_with_the_contract(
    repository: NodeRepository, case: dict[str, Any]
) -> None:
    """Each contract box holds, or not, as it says."""
    await _add(repository, "there", {"where": _point(*case["point"])})

    found = await _names(repository, "within", case["box"])

    assert found == ({"there"} if case["expected"] else set())


async def test_an_item_without_a_usable_point_is_never_near(
    repository: NodeRepository,
) -> None:
    """No point, or half of one, matches nowhere."""
    await _add(repository, "nothing", {})
    await _add(repository, "null", {"where": None})
    await _add(repository, "text", {"where": "Truro"})
    await _add(repository, "half", {"where": {"lat": 0}})
    await _add(repository, "placed", {"where": _point(0, 0)})
    everywhere = {"lat": 0, "lon": 0, "radius_m": 20_000_000}
    globe = {"south": -90, "west": -180, "north": 90, "east": 180}

    assert await _names(repository, "near", everywhere) == {"placed"}
    assert await _names(repository, "within", globe) == {"placed"}


async def test_has_and_has_no_location(repository: NodeRepository) -> None:
    """The two ways of asking whether a place is set."""
    await _add(repository, "nothing", {})
    await _add(repository, "placed", {"where": _point(1, 2)})

    assert await _names(repository, "not_empty") == {"placed"}
    assert await _names(repository, "empty") == {"nothing"}


async def test_a_table_column_matches_when_any_row_is_near(
    repository: NodeRepository,
) -> None:
    """One near row is enough."""
    await _add(
        repository, "tour", {"stops": [{"at": _point(10, 10)}, {"at": _point(0, 0)}]}
    )
    await _add(repository, "elsewhere", {"stops": [{"at": _point(10, 10)}]})
    near = {"lat": 0, "lon": 0, "radius_m": 100}

    assert await _names(repository, "near", near, key="stops", sub_key="at") == {"tour"}


async def _by_distance(
    repo: NodeRepository, direction: str, *, limit: int = 50
) -> list[str]:
    """Names from the nearest or furthest to the origin, read a page at a time."""
    origin = {"type": "gig", "key": "where", "lat": 0, "lon": 0}
    query = parse_query(
        {"v": 1, "sort": [{"by": "distance", "dir": direction, **origin}]}
    )
    resolution = resolve_fields(query, SCHEMAS)
    resolved = ResolvedQuery(
        query=query,
        field_kinds=resolution.kinds,
        search_exclusions={},
        today=date(2026, 10, 14),
        stale=resolution.stale,
    )
    names: list[str] = []
    after: Cursor | None = None
    while True:
        hits = await repo.search(
            scope=ContentFilter.of(OWNER), resolved=resolved, after=after, limit=limit
        )
        names += [hit.node.name for hit in hits]
        if len(hits) < limit:
            return names
        after = Cursor(sort_values=hits[-1].sort_values, id=hits[-1].node.id)


@pytest.mark.parametrize("limit", [1, 2, 50])
async def test_sorting_by_distance_pages_through_with_the_unplaced_last(
    repository: NodeRepository, limit: int
) -> None:
    """Either direction, across page breaks and ties; no place always comes last."""
    await _add(repository, "none", {})
    await _add(repository, "far", {"where": _point(0, 20)})
    await _add(repository, "near", {"where": _point(0.1, 0.1)})
    await _add(repository, "middle", {"where": _point(5, 5)})
    await _add(repository, "also middle", {"where": _point(5, 5)})

    assert await _by_distance(repository, "asc", limit=limit) == [
        "near",
        "middle",
        "also middle",
        "far",
        "none",
    ]
    assert await _by_distance(repository, "desc", limit=limit) == [
        "far",
        "middle",
        "also middle",
        "near",
        "none",
    ]
