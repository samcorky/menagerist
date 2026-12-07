"""media asset source

A file kept from a source's picture remembers which source and which picture, so it can
be credited. A person's own uploads have none.

Revision ID: c9e5a1d7b3f4
Revises: a7c3e9d1b5f2
Create Date: 2026-12-07 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9e5a1d7b3f4"
down_revision: str | None = "a7c3e9d1b5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "media_assets", sa.Column("source_provider", sa.String(), nullable=True)
    )
    op.add_column("media_assets", sa.Column("source_ref", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("media_assets", "source_ref")
    op.drop_column("media_assets", "source_provider")
