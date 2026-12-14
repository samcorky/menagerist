"""The outline of an area on the globe, as more than one module passes it around."""

from typing import Final

# Polygons of rings of (longitude, latitude) corners, as GeoJSON nests them: a
# polygon's first ring is its edge and the rest are holes in it. A point is inside
# the outline when it is inside any of its polygons, so they may overlap.
type Ring = tuple[tuple[float, float], ...]
type Polygon = tuple[Ring, ...]
type Outline = tuple[Polygon, ...]

# A ring closes on its first corner, so a triangle has four.
MIN_RING_POINTS: Final = 4
# Enough for a county drawn to about 100 m, and small enough to test quickly.
MAX_OUTLINE_POINTS: Final = 20_000


def outline_size(outline: Outline) -> int:
    """How many corners the outline has, over all its rings."""
    return sum(len(ring) for polygon in outline for ring in polygon)


def contains(outline: Outline, lat: float, lon: float) -> bool:
    """Whether the point is inside any of the outline's polygons, holes left out."""
    for polygon in outline:
        inside = False
        for ring in polygon:
            # Count the edges crossed going east; a hole's ring flips it back.
            for end in range(1, len(ring)):
                (x1, y1), (x2, y2) = ring[end - 1], ring[end]
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (
                    y2 - y1
                ):
                    inside = not inside
        if inside:
            return True
    return False
