"""Where a point is, and what counts as near it or inside a box.

The rule is shared with other adapters through
`shared/contracts/location-distance.json`.
"""

import math
from dataclasses import dataclass
from typing import Final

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
