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
