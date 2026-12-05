"""edge type parent

A connection type may be a subtype of another, named by its slug. No parent is the
default, so every existing type stays top-level. A type cannot be its own parent.

Revision ID: b2d6f0a4c8e3
Revises: a1c5e9f3b7d2
Create Date: 2026-12-04 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2d6f0a4c8e3"
down_revision: str | None = "a1c5e9f3b7d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("edge_types", sa.Column("parent", sa.String(), nullable=True))
    op.create_index("ix_edge_types_parent", "edge_types", ["parent"])
    op.create_check_constraint(
        "ck_edge_types_not_own_parent",
        "edge_types",
        "parent IS NULL OR parent <> slug",
    )


def downgrade() -> None:
    op.drop_constraint("ck_edge_types_not_own_parent", "edge_types", type_="check")
    op.drop_index("ix_edge_types_parent", table_name="edge_types")
    op.drop_column("edge_types", "parent")
