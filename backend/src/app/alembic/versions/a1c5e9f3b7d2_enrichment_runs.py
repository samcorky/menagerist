"""enrichment runs

The queue of work over many items: what each run covers, how far it has got and what
became of every item.

Revision ID: a1c5e9f3b7d2
Revises: b8d4f0a2c5e7
Create Date: 2026-12-04 19:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1c5e9f3b7d2"
down_revision: str | None = "b8d4f0a2c5e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "enrichment_runs",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("item_ids", postgresql.JSONB(), nullable=False),
        sa.Column("results", postgresql.JSONB(), nullable=False),
        sa.Column("grants", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", _TIMESTAMP, nullable=True),
        sa.Column("finished_at", _TIMESTAMP, nullable=True),
        sa.Column("undone_at", _TIMESTAMP, nullable=True),
        sa.Column("failure", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("updated_at", _TIMESTAMP, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_enrichment_runs_status_updated_at",
        "enrichment_runs",
        ["status", "updated_at"],
    )
    op.create_index(
        "ix_enrichment_runs_owner_id_id", "enrichment_runs", ["owner_id", "id"]
    )


def downgrade() -> None:
    op.drop_index("ix_enrichment_runs_owner_id_id", table_name="enrichment_runs")
    op.drop_index("ix_enrichment_runs_status_updated_at", table_name="enrichment_runs")
    op.drop_table("enrichment_runs")
