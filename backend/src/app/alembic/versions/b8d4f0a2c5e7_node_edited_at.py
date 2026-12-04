"""when an item was last edited by its owner

Existing items start from their updated time, so lists of recent work are not empty.

Revision ID: b8d4f0a2c5e7
Revises: a7c3e9f1b4d6
Create Date: 2026-12-04 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d4f0a2c5e7"
down_revision: str | None = "a7c3e9f1b4d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column("edited_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE nodes SET edited_at = updated_at")
    op.create_index(
        "ix_nodes_owner_edited_sort",
        "nodes",
        [
            "owner_id",
            sa.text(
                "(EXTRACT(epoch FROM timezone('UTC'::text, edited_at))"
                + "::double precision)"
            ),
            "id",
        ],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_nodes_owner_edited_sort", table_name="nodes")
    op.drop_column("nodes", "edited_at")
