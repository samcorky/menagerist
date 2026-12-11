"""The distance and box rule, held against the shared contract."""

import json
import uuid
from typing import Any

import pytest

from app.modules.graph.domain.location import (
    EARTH_RADIUS_M,
    Box,
    PlacePoint,
    PointGroup,
    distance_m,
    grid_cell,
    group_points,
    in_box,
    points_of,
)
from app.platform.shared_data import shared_data_path

CONTRACT = json.loads(
    shared_data_path("contracts/location-distance.json").read_text("utf-8")
)


def test_the_radius_is_the_contracts() -> None:
    """Both sides measure on the same sphere."""
    assert CONTRACT["earth_radius_m"] == EARTH_RADIUS_M


@pytest.mark.parametrize("case", CONTRACT["distances"], ids=lambda c: c["name"])
def test_distance(case: dict[str, Any]) -> None:
    """Each pair is the distance the contract says."""
    assert distance_m(*case["from"], *case["to"]) == pytest.approx(
        case["metres"], abs=0.01
    )


@pytest.mark.parametrize("case", CONTRACT["near"], ids=lambda c: c["name"])
def test_near(case: dict[str, Any]) -> None:
    """A point is near when it is no farther than the radius."""
    near = distance_m(*case["centre"], *case["point"]) <= case["radius_m"]

    assert near is case["expected"]


@pytest.mark.parametrize("case", CONTRACT["boxes"], ids=lambda c: c["name"])
def test_box(case: dict[str, Any]) -> None:
    """A box holds its edges, and may cross the 180th meridian."""
    lat, lon = case["point"]

    assert in_box(lat, lon, Box(**case["box"])) is case["expected"]


def test_the_points_of_an_items_values_and_table_rows() -> None:
    """Anything shaped like a place is a point, wherever it sits one level down."""
    attributes = {
        "where": {"lat": 1, "lon": 2.5, "label": "here"},
        "stops": [{"at": {"lat": 3, "lon": 4}, "note": "x"}, "odd", {"at": None}],
        "text": "Truro",
        "half": {"lat": 1},
        "yes": {"lat": True, "lon": 0},
        "off": {"lat": 91, "lon": 0},
    }

    assert points_of(attributes) == [
        PlacePoint(field="where", sub_key="", position=0, lat=1.0, lon=2.5),
        PlacePoint(field="stops", sub_key="at", position=0, lat=3.0, lon=4.0),
    ]


WORLD = Box(south=-90, west=-180, north=90, east=180)


def test_a_grid_cuts_the_longer_side_into_the_columns() -> None:
    """The square follows the wider or taller side, across 180 degrees too."""
    assert grid_cell(WORLD, 36) == 10
    assert grid_cell(Box(south=0, west=0, north=40, east=10), 4) == 10
    assert grid_cell(Box(south=0, west=170, north=1, east=-170), 4) == 5
    assert grid_cell(Box(south=0, west=0, north=0, east=0), 2) == 180


def test_points_are_grouped_by_square_and_those_outside_left_out() -> None:
    """A group has the mean of its points and the box that holds them."""
    first, second, third, outside = (uuid.UUID(int=n) for n in range(1, 5))
    area = Box(south=0, west=0, north=20, east=20)

    groups = group_points(
        [(third, 15, 15), (second, 3, 4), (first, 1, 2), (outside, 30, 1)], area, 10
    )

    assert groups == [
        PointGroup(count=2, lat=2, lon=3, area=Box(south=1, west=2, north=3, east=4)),
        PointGroup(
            count=1,
            lat=15,
            lon=15,
            area=Box(south=15, west=15, north=15, east=15),
            node_ids=(third,),
        ),
    ]


def test_a_group_all_at_one_spot_names_its_items_once_each_and_at_most_ten() -> None:
    """Zooming would never part them, so they are listed."""
    ids = [uuid.UUID(int=n) for n in range(1, 13)]
    points = [(node_id, 1.0, 1.0) for node_id in [ids[0], *ids]]

    [group] = group_points(points, WORLD, 10)

    assert group.count == 13
    assert group.node_ids == tuple(ids[:9])


def test_a_group_across_the_180th_meridian_stays_together() -> None:
    """The mean of 179 and -179 degrees is 180, not 0."""
    area = Box(south=-10, west=170, north=10, east=-170)

    [group] = group_points(
        [(uuid.UUID(int=1), 0, 179), (uuid.UUID(int=2), 0, -179)], area, 20
    )

    assert group.lon == 180
    assert (group.area.west, group.area.east) == (179, -179)
