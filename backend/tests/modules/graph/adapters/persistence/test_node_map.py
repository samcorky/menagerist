"""Both adapters group the same places the same way."""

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
from app.modules.graph.domain.location import Box, PointField, PointGroup
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import ResolvedQuery, parse_query
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.node_repository import NodeRepository

OWNER = uuid.UUID(int=401)
SCOPE = ContentFilter(user_id=OWNER)
WORLD = Box(south=-90, west=-180, north=90, east=180)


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


async def _add(
    repo: NodeRepository,
    name: str,
    attributes: dict[str, Any],
    owner: uuid.UUID = OWNER,
) -> Node:
    node = Node.create(owner_id=owner, name=name, attributes=attributes)
    await repo.add(node)
    return node


def _resolved(text: str | None = None) -> ResolvedQuery:
    raw: dict[str, Any] = {"v": 1}
    if text:
        raw["where"] = {"op": "and", "children": [{"kind": "text", "q": text}]}
    return ResolvedQuery(
        query=parse_query(raw),
        field_kinds={},
        search_exclusions={},
        today=date(2026, 1, 1),
    )


async def _groups(
    repo: NodeRepository,
    area: Box = WORLD,
    cell: float = 10,
    *,
    text: str | None = None,
    field: PointField | None = None,
) -> list[PointGroup]:
    return await repo.map_points(
        scope=SCOPE, resolved=_resolved(text), area=area, cell=cell, field=field
    )


async def test_nearby_places_make_one_group_and_a_lone_one_names_its_item(
    repository: NodeRepository,
) -> None:
    """Groups run south to north and hold the mean and bounds of their places."""
    await _add(repository, "one", {"where": _point(1, 2)})
    await _add(repository, "two", {"where": _point(3, 4)})
    lone = await _add(repository, "three", {"where": _point(45, 45)})
    await _add(repository, "theirs", {"where": _point(1, 2)}, owner=uuid.UUID(int=9))

    south, north = await _groups(repository)

    assert (south.count, south.lat, south.lon) == (2, 2, 3)
    assert south.area == Box(south=1, west=2, north=3, east=4)
    assert south.node_ids == ()
    assert (north.count, north.node_ids) == (1, (lone.id,))


async def test_only_places_in_the_area_of_matching_items_are_grouped(
    repository: NodeRepository,
) -> None:
    """The query and the area both narrow what is shown."""
    kept = await _add(repository, "blue plaque", {"where": _point(1, 1)})
    await _add(repository, "red post box", {"where": _point(1, 1)})
    await _add(repository, "blue far away", {"where": _point(60, 1)})

    [group] = await _groups(
        repository, Box(south=0, west=0, north=10, east=10), text="blue"
    )

    assert group.node_ids == (kept.id,)


async def test_table_rows_count_and_one_field_can_be_chosen(
    repository: NodeRepository,
) -> None:
    """Each place counts, wherever in the item it is."""
    node = await _add(
        repository,
        "tour",
        {
            "home": _point(1, 1),
            "stops": [{"at": _point(1, 1)}, {"at": _point(1, 1)}],
        },
    )

    [every] = await _groups(repository)
    [stops] = await _groups(repository, field=PointField(key="stops", sub_key="at"))

    assert (every.count, every.node_ids) == (3, (node.id,))
    assert stops.count == 2


async def test_an_area_across_the_180th_meridian_keeps_its_group_together(
    repository: NodeRepository,
) -> None:
    """The mean of places either side of it is on it."""
    await _add(repository, "west", {"where": _point(0, 179)})
    await _add(repository, "east", {"where": _point(0, -179)})

    [group] = await _groups(
        repository, Box(south=-10, west=170, north=10, east=-170), 20
    )

    assert (group.count, group.lon) == (2, 180)
    assert (group.area.west, group.area.east) == (179, -179)


async def test_items_without_a_place_are_counted_up_to_the_limit(
    repository: NodeRepository,
) -> None:
    """An item has none when it holds no place in the field asked about."""
    await _add(repository, "placed", {"where": _point(1, 1)})
    await _add(repository, "bare", {})
    await _add(repository, "also bare", {})

    async def unplaced(text: str | None = None, **options: Any) -> int:  # noqa: ANN401
        return await repository.count_unplaced(
            scope=SCOPE, resolved=_resolved(text), **{"limit": 10, **options}
        )

    assert await unplaced() == 2
    assert await unplaced(limit=1) == 1
    assert await unplaced(field=PointField(key="other")) == 3
    assert await unplaced("also") == 1
