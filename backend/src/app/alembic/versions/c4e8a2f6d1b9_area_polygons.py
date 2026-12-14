"""area polygons.

An area's outline was one flat list of rings, inside where an odd number covered a
point, so overlapping parts cancelled each other. It is now a list of polygons, each
an edge and its holes.

Revision ID: c4e8a2f6d1b9
Revises: b9d5f1a3c7e2
Create Date: 2026-12-14 12:00:00.000000

"""

from collections.abc import Sequence
from itertools import pairwise

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4e8a2f6d1b9"
down_revision: str | None = "b9d5f1a3c7e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

Ring = list[list[float]]

_areas = sa.table(
    "areas", sa.column("id", sa.Uuid()), sa.column("outline", postgresql.JSONB())
)


def _size(ring: Ring) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in pairwise(ring)))


def _holds(ring: Ring, corner: list[float]) -> bool:
    """Whether the corner is inside the ring or on its edge."""
    x, y = corner
    inside = False
    for (ax, ay), (bx, by) in pairwise(ring):
        on_line = abs((bx - ax) * (y - ay) - (by - ay) * (x - ax)) <= 1e-12
        within = min(ax, bx) <= x <= max(ax, bx) and min(ay, by) <= y <= max(ay, by)
        if on_line and within:
            return True
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def _polygons(rings: list[Ring]) -> list[list[Ring]]:
    """Sort flat rings into polygons: a ring wholly inside an edge is its hole.

    A ring inside a hole is an island, so a polygon of its own. Rings that only
    partly overlap are each a polygon, and so no longer cancel where they meet.
    """
    largest_first = sorted(range(len(rings)), key=lambda i: -_size(rings[i]))
    polygons: list[list[Ring]] = []
    placed: list[tuple[Ring, int, list[Ring] | None]] = []
    for index in largest_first:
        ring = rings[index]
        around = [
            (depth, polygon)
            for other, depth, polygon in placed
            if all(_holds(other, corner) for corner in ring)
        ]
        depth, polygon = max(around, key=lambda a: a[0], default=(-1, None))
        if polygon is not None and depth % 2 == 0:
            polygon.append(ring)
            placed.append((ring, depth + 1, None))
        else:
            made = [ring]
            polygons.append(made)
            placed.append((ring, depth + 1, made))
    return polygons


def upgrade() -> None:
    connection = op.get_bind()
    for area_id, rings in connection.execute(sa.select(_areas)).all():
        connection.execute(
            _areas.update()
            .where(_areas.c.id == area_id)
            .values(outline=_polygons(rings))
        )


def downgrade() -> None:
    connection = op.get_bind()
    for area_id, polygons in connection.execute(sa.select(_areas)).all():
        connection.execute(
            _areas.update()
            .where(_areas.c.id == area_id)
            .values(outline=[ring for polygon in polygons for ring in polygon])
        )
