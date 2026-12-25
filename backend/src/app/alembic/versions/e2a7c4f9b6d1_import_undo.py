"""import undo

An import can be undone, and its record says what that took back.

Revision ID: e2a7c4f9b6d1
Revises: c5f9e3a7b1d8
Create Date: 2026-12-25 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e2a7c4f9b6d1"
down_revision: str | None = "c5f9e3a7b1d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """An import made before this names no history entries, so it is not undoable."""
    op.add_column(
        "item_imports",
        sa.Column("undoable", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("item_imports", sa.Column("undo", postgresql.JSONB(), nullable=True))
    op.add_column("item_imports", sa.Column("undo_failure", sa.String(), nullable=True))
    op.add_column(
        "item_imports",
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "item_imports",
        sa.Column("undo_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("source_links", sa.Column("replaced_id", sa.Uuid(), nullable=True))
    op.create_index("ix_history_entries_run_id", "history_entries", ["run_id"])


def downgrade() -> None:
    """Drop imports in a state nothing before this can read, then the columns."""
    op.execute("DELETE FROM item_imports WHERE status LIKE 'undo%'")
    op.drop_index("ix_history_entries_run_id", table_name="history_entries")
    op.drop_column("source_links", "replaced_id")
    for column in ("undo_attempts", "undone_at", "undo_failure", "undo", "undoable"):
        op.drop_column("item_imports", column)
