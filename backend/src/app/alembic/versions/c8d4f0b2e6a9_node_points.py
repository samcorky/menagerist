"""node points

Where each item's places are, so a search by place need not read every item.
Derived from the items; the ones already there are filled in here.

Revision ID: c8d4f0b2e6a9
Revises: b7c3e9a1d5f8
Create Date: 2026-12-11 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d4f0b2e6a9"
down_revision: str | None = "b7c3e9a1d5f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `domain.location.points_of` in SQL, written once for the items that exist now;
# a test holds the two together. The CASEs keep a cast away from anything that
# is not a number, an object or a list.
BACKFILL = """
WITH fields AS (
    SELECT n.id AS node_id, n.owner_id, f.key AS field, f.value
    FROM nodes n,
    jsonb_each(CASE WHEN jsonb_typeof(n.attributes) = 'object'
                    THEN n.attributes ELSE '{}'::jsonb END) AS f
),
places AS (
    SELECT node_id, owner_id, field, '' AS sub_key, 0 AS position, value
    FROM fields
    UNION ALL
    SELECT node_id, owner_id, field, cell.key, entry.number - 1, cell.value
    FROM fields,
    jsonb_array_elements(CASE WHEN jsonb_typeof(fields.value) = 'array'
                              THEN fields.value ELSE '[]'::jsonb END)
        WITH ORDINALITY AS entry(item, number),
    jsonb_each(CASE WHEN jsonb_typeof(entry.item) = 'object'
                    THEN entry.item ELSE '{}'::jsonb END) AS cell
),
numbers AS (
    SELECT node_id, owner_id, field, sub_key, position,
        CASE WHEN jsonb_typeof(value -> 'lat') = 'number'
             THEN (value ->> 'lat')::numeric END AS lat,
        CASE WHEN jsonb_typeof(value -> 'lon') = 'number'
             THEN (value ->> 'lon')::numeric END AS lon
    FROM places
)
INSERT INTO node_points (node_id, owner_id, field, sub_key, position, lat, lon)
SELECT node_id, owner_id, field, sub_key, position, lat, lon
FROM numbers
WHERE lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
"""


def upgrade() -> None:
    op.create_table(
        "node_points",
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("field", sa.String(), nullable=False),
        sa.Column("sub_key", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["node_id"], ["nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("node_id", "field", "sub_key", "position"),
    )
    op.execute(BACKFILL)
    op.create_index(
        "ix_node_points_field_lat",
        "node_points",
        ["field", "sub_key", "lat"],
    )


def downgrade() -> None:
    op.drop_index("ix_node_points_field_lat", table_name="node_points")
    op.drop_table("node_points")
