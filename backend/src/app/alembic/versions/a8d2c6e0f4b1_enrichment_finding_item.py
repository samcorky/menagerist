"""enrichment finding item

The item a connection finding is about.

Revision ID: a8d2c6e0f4b1
Revises: e7c1a5d9b3f4
Create Date: 2026-12-22 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8d2c6e0f4b1"
down_revision: str | None = "e7c1a5d9b3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("enrichment_findings", sa.Column("item_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("enrichment_findings", "item_id")
