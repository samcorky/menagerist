"""history group

An entry can name the group of changes it belongs to, so a hand-applied review can be
undone as one, without counting as a bulk run.

Revision ID: d3b6c9e2f5a8
Revises: c1f4a8d2e6b3
Create Date: 2026-12-24 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d3b6c9e2f5a8"
down_revision: str | None = "c1f4a8d2e6b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("history_entries", sa.Column("group_id", sa.Uuid(), nullable=True))
    op.create_index("ix_history_entries_group_id", "history_entries", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_history_entries_group_id", table_name="history_entries")
    op.drop_column("history_entries", "group_id")
