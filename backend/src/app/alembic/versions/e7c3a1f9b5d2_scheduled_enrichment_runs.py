"""scheduled enrichment runs

Marks a run the scheduled source check queued, so a person can tell it from their
own. Every existing run reads as the person's.

Revision ID: e7c3a1f9b5d2
Revises: d5e1a9c7f3b2
Create Date: 2026-12-27 22:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7c3a1f9b5d2"
down_revision: str | None = "d5e1a9c7f3b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the flag, false for every run already kept."""
    op.add_column(
        "enrichment_runs",
        sa.Column("scheduled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    """Drop the flag."""
    op.drop_column("enrichment_runs", "scheduled")
