"""job_run_arguments_result

What a manual run was asked to do (`arguments`) and what it did (`result`), kept on
the run so its history can show both.

Revision ID: d6b0f4e8c2a3
Revises: c5a9e3d7b1f2
Create Date: 2026-12-22 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d6b0f4e8c2a3"
down_revision: str | None = "c5a9e3d7b1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `arguments` (empty for every existing run) and `result`."""
    op.add_column(
        "job_runs",
        sa.Column(
            "arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "job_runs",
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Drop both columns."""
    op.drop_column("job_runs", "result")
    op.drop_column("job_runs", "arguments")
