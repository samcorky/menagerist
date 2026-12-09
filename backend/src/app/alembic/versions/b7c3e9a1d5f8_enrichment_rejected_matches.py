"""enrichment rejected matches

Records the source records a person ruled out for an item, so they are not offered
or linked again.

Revision ID: b7c3e9a1d5f8
Revises: a3d9f1c7e5b2
Create Date: 2026-12-09 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c3e9a1d5f8"
down_revision: str | None = "a3d9f1c7e5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "enrichment_rejected_matches",
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("detail", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("updated_at", _TIMESTAMP, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_enrichment_rejected_matches_owner_item_record",
        "enrichment_rejected_matches",
        ["owner_id", "item_id", "provider", "external_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_enrichment_rejected_matches_owner_item_record",
        table_name="enrichment_rejected_matches",
    )
    op.drop_table("enrichment_rejected_matches")
