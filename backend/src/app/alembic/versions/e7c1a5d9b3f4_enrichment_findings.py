"""enrichment findings

What a scan of a person's collection found for them to act on or set aside.

Revision ID: e7c1a5d9b3f4
Revises: d6b0f4e8c2a3
Create Date: 2026-12-22 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e7c1a5d9b3f4"
down_revision: str | None = "d6b0f4e8c2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "enrichment_findings",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("hub_kind", sa.String(), nullable=False),
        sa.Column("hub_id", sa.String(), nullable=False),
        sa.Column("hub_title", sa.String(), nullable=False),
        sa.Column("group_label", sa.String(), nullable=False),
        sa.Column("work_kind", sa.String(), nullable=False),
        sa.Column("have", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("at_least", sa.Boolean(), nullable=False),
        sa.Column("missing", postgresql.JSONB(), nullable=False),
        sa.Column("owned_item_ids", postgresql.JSONB(), nullable=False),
        sa.Column("dismissed_at", _TIMESTAMP, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("updated_at", _TIMESTAMP, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_enrichment_findings_owner_hub",
        "enrichment_findings",
        ["owner_id", "provider", "hub_kind", "hub_id", "work_kind"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_enrichment_findings_owner_hub", table_name="enrichment_findings")
    op.drop_table("enrichment_findings")
