"""import kind

An uploaded import file is a CSV or, now, an exported bundle with its pictures.

Revision ID: c5f9e3a7b1d8
Revises: b4e8d2f6a0c7
Create Date: 2026-12-25 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5f9e3a7b1d8"
down_revision: str | None = "b4e8d2f6a0c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Every file uploaded before was a CSV."""
    op.add_column(
        "item_imports",
        sa.Column("kind", sa.String(), server_default="csv", nullable=False),
    )


def downgrade() -> None:
    """Drop bundles, which nothing before this can read, then the column."""
    op.execute("DELETE FROM item_imports WHERE kind <> 'csv'")
    op.drop_column("item_imports", "kind")
