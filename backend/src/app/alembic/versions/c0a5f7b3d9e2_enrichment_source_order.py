"""give each type source a place in the order a type lists them

A type can be enriched from several sources, and the first is the one used first.
Types that already had several keep the order they were shown in: by provider.

Revision ID: c0a5f7b3d9e2
Revises: b9f4e6a2c8d1
Create Date: 2026-12-01 10:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c0a5f7b3d9e2"
down_revision: str | None = "b9f4e6a2c8d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_type_sources",
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        sa.text(
            """
            UPDATE enrichment_type_sources AS source
            SET position = ranked.place
            FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY owner_id, type_id ORDER BY provider
                       ) - 1 AS place
                FROM enrichment_type_sources
            ) AS ranked
            WHERE source.id = ranked.id
            """
        )
    )


def downgrade() -> None:
    op.drop_column("enrichment_type_sources", "position")
