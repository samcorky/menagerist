"""Where a point is, and what counts as near it or inside a box.

The rule is shared with other adapters through
`shared/contracts/location-distance.json`.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

# The mean radius of the Earth (IUGG), for the great-circle distance on a sphere.
EARTH_RADIUS_M: Final = 6_371_008.8
# Half way round the world: nothing is farther.
MAX_RADIUS_M: Final = math.pi * EARTH_RADIUS_M


@dataclass(frozen=True, kw_only=True)
class NearPoint:
    """Within `radius_m` metres of a point."""

    lat: float
    lon: float
    radius_m: float


@dataclass(frozen=True, kw_only=True)
class Box:
    """Between two latitudes and two longitudes.

    `west` greater than `east` is a box that crosses the 180th meridian.
    """

    south: float
    west: float
    north: float
    east: float


@dataclass(frozen=True, kw_only=True)
class PlacePoint:
    """Where one value of an item is: its field, and the table row it is in.

    `sub_key` is empty for a field of the item itself, and `position` is then 0.
    """

    field: str
    sub_key: str
    position: int
    lat: float
    lon: float


def _degrees(value: object, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if -limit <= value <= limit else None


def point_of(value: object) -> tuple[float, float] | None:
    """The latitude and longitude of a value that is a place on the globe."""
    if not isinstance(value, Mapping):
        return None
    lat = _degrees(value.get("lat"), 90)
    lon = _degrees(value.get("lon"), 180)
    return None if lat is None or lon is None else (lat, lon)


def points_of(attributes: Mapping[str, Any]) -> list[PlacePoint]:
    """Every place an item's values hold, in a field or in a table column.

    Judged by shape alone, so it needs no item type and stays right when a
    field's kind or an item's type changes. A search still reads the value
    itself, so a point nothing asks about does no harm.
    """
    found: list[PlacePoint] = []

    def add(field: str, sub_key: str, position: int, value: object) -> None:
        point = point_of(value)
        if point is not None:
            found.append(
                PlacePoint(
                    field=field,
                    sub_key=sub_key,
                    position=position,
                    lat=point[0],
                    lon=point[1],
                )
            )

    for field, value in attributes.items():
        add(field, "", 0, value)
        if isinstance(value, list):
            for position, row in enumerate(value):
                if isinstance(row, Mapping):
                    for sub_key, cell in row.items():
                        add(field, sub_key, position, cell)
    return found


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The haversine distance in metres between two points in decimal degrees."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    half_phi = math.sin((phi2 - phi1) / 2)
    half_lambda = math.sin(math.radians(lon2 - lon1) / 2)
    a = half_phi**2 + math.cos(phi1) * math.cos(phi2) * half_lambda**2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def in_box(lat: float, lon: float, box: Box) -> bool:
    """Whether a point is inside the box, its edges included."""
    if not box.south <= lat <= box.north:
        return False
    if box.west <= box.east:
        return box.west <= lon <= box.east
    return lon >= box.west or lon <= box.east
