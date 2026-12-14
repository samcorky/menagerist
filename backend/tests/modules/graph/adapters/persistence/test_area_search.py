"""Searching inside a saved area gives the contract's answers on both adapters."""

import json
import uuid
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    build_in_memory_graph_repos,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.area import Area
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos

_CONTRACT = json.loads(
    (
        Path(__file__).parents[5].parent / "shared" / "contracts" / "location-area.json"
    ).read_text(encoding="utf-8")
)
OWNER, OTHER = uuid.UUID(int=1), uuid.UUID(int=2)
TODAY = date(2026, 12, 13)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repos(request: pytest.FixtureRequest) -> GraphRepos:
    """Either adapter, empty."""
    if request.param == "in_memory":
        return build_in_memory_graph_repos()
    return build_graph_repos(request.getfixturevalue("db_session"))


def _inside(area_id: uuid.UUID) -> dict[str, Any]:
    condition = {
        "kind": "field",
        "field_kind": "location",
        "key": "spot",
        "op": "in_area",
        "value": {"area": str(area_id)},
    }
    return {"v": 1, "where": {"op": "and", "children": [condition]}}


async def _found(repos: GraphRepos, area_id: uuid.UUID) -> tuple[set[str], list[str]]:
    scope = ContentFilter.of(OWNER)
    resolved, warnings = await prepare_query(
        repos, _inside(area_id), TODAY, scope=scope
    )
    hits = await repos.nodes.search(
        scope=scope, resolved=resolved, after=None, limit=100
    )
    return {hit.node.name for hit in hits}, [w.message for w in warnings]


@pytest.mark.parametrize("name", _CONTRACT["outlines"])
async def test_the_contracts_points_are_found_or_not(
    repos: GraphRepos, name: str
) -> None:
    """One item at each point, and the area's search returns those inside."""
    outline = tuple(
        tuple(tuple((float(lon), float(lat)) for lon, lat in ring) for ring in polygon)
        for polygon in _CONTRACT["outlines"][name]
    )
    area = Area.create(owner_id=OWNER, name=name, outline=outline)
    assert repos.areas is not None
    await repos.areas.add(area)
    expected = set()
    spot = {"type": "object", "x-menagerist": {"kind": "location"}}
    cases = [c for c in _CONTRACT["cases"] if c["outline"] == name]
    for number, case in enumerate(cases):
        node = Node.create(owner_id=OWNER, name=str(number))
        node.attributes = {"spot": {"lat": case["lat"], "lon": case["lon"]}}
        node.extra_schema = {"type": "object", "properties": {"spot": spot}}
        await repos.nodes.add(node)
        if case["inside"]:
            expected.add(str(number))

    found, warnings = await _found(repos, area.id)

    assert found == expected
    assert warnings == []


async def test_an_area_that_is_not_the_callers_matches_nothing(
    repos: GraphRepos,
) -> None:
    """Someone else's reads like a deleted one, and says so."""
    ring = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0))
    theirs = Area.create(owner_id=OTHER, name="theirs", outline=((ring,),))
    assert repos.areas is not None
    await repos.areas.add(theirs)

    for area_id in (theirs.id, uuid.UUID(int=99)):
        found, warnings = await _found(repos, area_id)

        assert found == set()
        assert warnings == ["That area no longer exists."]
