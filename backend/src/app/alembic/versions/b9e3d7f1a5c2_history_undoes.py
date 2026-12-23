"""history undoes

An undo entry names the entry it puts back.

Revision ID: b9e3d7f1a5c2
Revises: a8d2c6e0f4b1
Create Date: 2026-12-23 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9e3d7f1a5c2"
down_revision: str | None = "a8d2c6e0f4b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("history_entries", sa.Column("undoes", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("history_entries", "undoes")
