"""process metrics

What each web worker and scheduler worker has counted since it started, saved by it
every minute, so a metrics scrape from any container adds every process up.

Revision ID: d9b4e1a7c3f2
Revises: c4e8a2f6d0b3
Create Date: 2026-12-29 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d9b4e1a7c3f2"
down_revision: str | None = "c4e8a2f6d0b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add one row per process, found by when it last saved."""
    op.create_table(
        "process_metrics",
        sa.Column("process_id", sa.String(), nullable=False),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("samples", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("process_id"),
    )
    op.create_index(
        "ix_process_metrics_written_at",
        "process_metrics",
        ["written_at"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the table; the counts in it are only ever a few minutes old."""
    op.drop_index("ix_process_metrics_written_at", table_name="process_metrics")
    op.drop_table("process_metrics")
