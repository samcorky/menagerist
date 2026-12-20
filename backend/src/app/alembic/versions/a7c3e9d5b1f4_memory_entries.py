"""memory entries

What the app remembers for a person, apart from their settings: lists that grow as
they use it. The name suggestions turned down, and when the waiting page was last
opened, are moved here from their settings.

Revision ID: a7c3e9d5b1f4
Revises: d9e5a1c3f7b2
Create Date: 2026-12-20 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7c3e9d5b1f4"
down_revision: str | None = "d9e5a1c3f7b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each person's turned-down suggestions were a list of `item:item` texts in one setting.
MOVE_DISMISSED = """
INSERT INTO memory_entries (id, owner_id, list_key, key, value, at, removed)
SELECT gen_random_uuid(), s.owner_id, 'name_matches.dismissed', e.pair,
       '{}'::jsonb, s.updated_at, false
FROM setting_values s,
     jsonb_array_elements_text(
         CASE WHEN jsonb_typeof(s.value) = 'array' THEN s.value ELSE '[]'::jsonb END
     ) AS e(pair)
WHERE s.scope = 'user' AND s.key = 'name_matches.dismissed'
  AND s.owner_id IS NOT NULL AND length(e.pair) BETWEEN 1 AND 300
ON CONFLICT DO NOTHING
"""

# When the page of what the runs left waiting was last opened: a text in one setting.
MOVE_WAITING_SEEN = """
INSERT INTO memory_entries (id, owner_id, list_key, key, value, at, removed)
SELECT gen_random_uuid(), s.owner_id, 'sources.waiting_seen', 'seen',
       jsonb_build_object('at', s.value #>> '{}'), s.updated_at, false
FROM setting_values s
WHERE s.scope = 'user' AND s.key = 'enrichment_schedule.waiting_seen_at'
  AND s.owner_id IS NOT NULL AND jsonb_typeof(s.value) = 'string'
  AND length(s.value #>> '{}') BETWEEN 1 AND 40
ON CONFLICT DO NOTHING
"""


def upgrade() -> None:
    op.create_table(
        "memory_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("list_key", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_memory_entries_owner",
        "memory_entries",
        ["owner_id", "list_key", "key"],
        unique=True,
    )
    op.execute(MOVE_DISMISSED)
    op.execute(MOVE_WAITING_SEEN)
    op.execute(
        "DELETE FROM setting_values WHERE key IN "
        + "('name_matches.dismissed', 'enrichment_schedule.waiting_seen_at')"
    )


def downgrade() -> None:
    op.drop_index("uq_memory_entries_owner", table_name="memory_entries")
    op.drop_table("memory_entries")
