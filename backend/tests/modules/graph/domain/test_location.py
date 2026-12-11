"""The distance and box rule, held against the shared contract."""

import json
from typing import Any

import pytest

from app.modules.graph.domain.location import EARTH_RADIUS_M, Box, distance_m, in_box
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
