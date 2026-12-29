"""api token never expires

A personal access token may be made that never expires, where the server allows it:
its expiry is left empty. Every existing token keeps its expiry. When the server
stops allowing them, each is given an expiry, and when that happened is kept so the
owner can be told why.

Revision ID: c4e8a2f6d0b3
Revises: f3a8c2e6b1d4
Create Date: 2026-12-29 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e8a2f6d0b3"
down_revision: str | None = "f3a8c2e6b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Let a token's expiry be empty, and add when it was limited."""
    op.alter_column(
        "api_tokens",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.add_column(
        "api_tokens",
        sa.Column("expiry_limited_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Remove tokens that never expire, then require an expiry again."""
    op.drop_column("api_tokens", "expiry_limited_at")
    op.execute("DELETE FROM api_tokens WHERE expires_at IS NULL")
    op.alter_column(
        "api_tokens",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
