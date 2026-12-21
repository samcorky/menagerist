"""thumbnail sizes

The larger thumbnails kept beside a photo's small one, so a screen can pick the size
that suits it. Existing photos have none until their thumbnails are regenerated.

Revision ID: b4f8c2a6d0e9
Revises: a7c3e9d5b1f4
Create Date: 2026-12-21 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b4f8c2a6d0e9"
down_revision: str | None = "a7c3e9d5b1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the sizes column, empty for every photo."""
    op.add_column(
        "media_assets",
        sa.Column(
            "thumbnail_sizes",
            postgresql.ARRAY(sa.Integer()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Drop the sizes column."""
    op.drop_column("media_assets", "thumbnail_sizes")
