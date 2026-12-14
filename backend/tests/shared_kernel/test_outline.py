"""Whether a point is inside an outline."""

import pytest

from app.shared_kernel.outline import Ring, contains


def _square(west: float, size: float) -> Ring:
    east = west + size
    return ((west, west), (east, west), (east, east), (west, east), (west, west))


@pytest.mark.parametrize(
    ("at", "inside"),
    [(0.5, True), (1.5, False), (4.0, False), (10.5, True)],
    ids=["in the edge", "in its hole", "outside", "in a second part"],
)
def test_a_point_is_inside_an_outline_or_not(at: float, inside: bool) -> None:
    """Holes are left out, and any part counts."""
    outline = ((_square(0, 3), _square(1, 1)), (_square(10, 1),))

    assert contains(outline, at, at) is inside
