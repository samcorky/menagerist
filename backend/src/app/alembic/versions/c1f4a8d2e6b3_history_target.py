"""history target

A file's entry names what it was attached to, so an undo can find a connection again.

Revision ID: c1f4a8d2e6b3
Revises: b9e3d7f1a5c2
Create Date: 2026-12-23 17:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1f4a8d2e6b3"
down_revision: str | None = "b9e3d7f1a5c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("history_entries", sa.Column("target_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("history_entries", "target_id")
