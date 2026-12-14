"""Where a point is, and what counts as near it or inside a box.

The rule is shared with other adapters through
`shared/contracts/location-distance.json`.
"""

import math
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from app.shared_kernel.outline import Outline, Ring  # noqa: TC001

# The mean radius of the Earth (IUGG), for the great-circle distance on a sphere.
EARTH_RADIUS_M: Final = 6_371_008.8
# How many items a group lists when they are all at one spot.
SPOT_ITEMS: Final = 10
# How close to an edge still counts as on it, in degrees: PostgreSQL's own slack.
EDGE_SLACK: Final = 1e-6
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
class AreaRef:
    """Inside a saved area, named by its id."""

    area: uuid.UUID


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


def _on_edge(
    x: float, y: float, a: tuple[float, float], b: tuple[float, float]
) -> bool:
    """Whether (x, y) lies on the line from `a` to `b`, as PostgreSQL judges it."""
    (ax, ay), (bx, by) = a, b
    cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
    length = math.hypot(bx - ax, by - ay)
    if abs(cross) > EDGE_SLACK * max(length, 1.0):
        return False
    return (
        min(ax, bx) - EDGE_SLACK <= x <= max(ax, bx) + EDGE_SLACK
        and min(ay, by) - EDGE_SLACK <= y <= max(ay, by) + EDGE_SLACK
    )


def _ring_covers(ring: Ring, x: float, y: float) -> bool:
    """Whether the ring holds the point, its edge included."""
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        if _on_edge(x, y, a, b):
            return True
        (ax, ay), (bx, by) = a, b
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def in_outline(lat: float, lon: float, outline: Outline) -> bool:
    """Whether a point is inside an area: in a polygon, and in none of its holes.

    The rings are read flat, as longitude and latitude on a plane, which is how they
    are drawn. A point on an edge counts as covered by that ring, so one on the edge
    of a hole is in the hole.
    """
    return any(
        _ring_covers(edge, lon, lat)
        and not any(_ring_covers(hole, lon, lat) for hole in holes)
        for edge, *holes in outline
    )


def box_of(outline: Outline) -> Box:
    """The smallest box holding every polygon."""
    lons = [lon for polygon in outline for lon, _ in polygon[0]]
    lats = [lat for polygon in outline for _, lat in polygon[0]]
    return Box(south=min(lats), west=min(lons), north=max(lats), east=max(lons))


@dataclass(frozen=True, kw_only=True)
class PointField:
    """One location field; `sub_key` is a table's column, else empty."""

    key: str
    sub_key: str = ""


@dataclass(frozen=True, kw_only=True)
class PointGroup:
    """The places in one square of a map's grid.

    `lat` and `lon` are their mean and `area` the smallest box holding them.
    `node_ids` lists whose they are only when they are all at one spot, where
    zooming in would never part them.
    """

    count: int
    lat: float
    lon: float
    area: Box
    node_ids: tuple[uuid.UUID, ...] = ()


def east_of(west: float, lon: float) -> float:
    """Degrees travelled eastwards from `west` to `lon`, from 0 to 360."""
    return lon - west + 360 if lon < west else lon - west


def longitude(degrees: float) -> float:
    """Bring a longitude carried past the 180th meridian back into range."""
    return degrees - 360 if degrees > 180 else degrees


def grid_cell(area: Box, columns: int) -> float:
    """The side in degrees of a square that cuts the longer side into `columns`."""
    width = area.east - area.west
    if width <= 0:
        width += 360
    return max(width, area.north - area.south, 1e-6) / columns


def group_points(
    points: Iterable[tuple[uuid.UUID, float, float]], area: Box, cell: float
) -> list[PointGroup]:
    """Group the (item, latitude, longitude) points inside `area` by grid square.

    Groups come south to north, then west to east.
    """
    squares: dict[tuple[int, int], list[tuple[uuid.UUID, float, float]]] = {}
    for node_id, lat, lon in points:
        if not in_box(lat, lon, area):
            continue
        east = east_of(area.west, lon)
        square = (math.floor((lat - area.south) / cell), math.floor(east / cell))
        squares.setdefault(square, []).append((node_id, lat, east))
    groups: list[PointGroup] = []
    for square in sorted(squares):
        members = squares[square]
        lats = [lat for _, lat, _ in members]
        easts = [east for _, _, east in members]
        one_spot = min(lats) == max(lats) and min(easts) == max(easts)
        ids = sorted(node_id for node_id, _, _ in members)[:SPOT_ITEMS]
        groups.append(
            PointGroup(
                count=len(members),
                lat=sum(lats) / len(members),
                lon=longitude(area.west + sum(easts) / len(members)),
                area=Box(
                    south=min(lats),
                    west=longitude(area.west + min(easts)),
                    north=max(lats),
                    east=longitude(area.west + max(easts)),
                ),
                node_ids=tuple(dict.fromkeys(ids)) if one_spot else (),
            )
        )
    return groups
