"""The outline of an area on the globe, as more than one module passes it around."""

from typing import Final

# Rings of (longitude, latitude) corners. A point is inside the outline when an odd
# number of rings cover it, so holes and separate parts need no marking.
type Ring = tuple[tuple[float, float], ...]
type Outline = tuple[Ring, ...]

# A ring closes on its first corner, so a triangle has four.
MIN_RING_POINTS: Final = 4
# Enough for a county drawn to about 100 m, and small enough to test quickly.
MAX_OUTLINE_POINTS: Final = 20_000


def outline_size(outline: Outline) -> int:
    """How many corners the outline has, over all its rings."""
    return sum(len(ring) for ring in outline)
