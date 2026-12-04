"""history entries

One row per change to an item or a connection, written with the change.

Revision ID: a7c3e9f1b4d6
Revises: d1b6a8c4e0f3
Create Date: 2026-12-04 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7c3e9f1b4d6"
down_revision: str | None = "d1b6a8c4e0f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "history_entries",
        sa.Column("subject_kind", sa.String(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("item_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("via_token", sa.Boolean(), nullable=False),
        sa.Column("cause", sa.String(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("changes", postgresql.JSONB(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_history_entries_item_ids",
        "history_entries",
        ["item_ids"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_history_entries_owner_id_at", "history_entries", ["owner_id", "at"]
    )


def downgrade() -> None:
    op.drop_index("ix_history_entries_owner_id_at", table_name="history_entries")
    op.drop_index("ix_history_entries_item_ids", table_name="history_entries")
    op.drop_table("history_entries")
