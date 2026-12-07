"""media attachment set

A file attached to an item can belong to a set, named by the key of a media field of the
item's type. None is the item's default set, which every existing file stays in.

Revision ID: a7c3e9d1b5f2
Revises: f6b0d4e8c2a7
Create Date: 2026-12-07 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3e9d1b5f2"
down_revision: str | None = "f6b0d4e8c2a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "media_attachments", sa.Column("field_key", sa.String(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("media_attachments", "field_key")
