"""Explicit user-transfer tables and ownership stamping."""

import json
from typing import TYPE_CHECKING

from app.modules.backup.domain.errors import CorruptBackupError
from app.shared_kernel.errors import noted

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

OWNED_TABLES = frozenset(
    {
        "presets",
        "node_types",
        "edge_types",
        "nodes",
        "edges",
        "collections",
        "media_assets",
        "example_installations",
        "source_links",
        "enrichment_links",
        "enrichment_rejected_matches",
        "enrichment_type_sources",
        "areas",
        "saved_views",
        "saved_mappings",
    }
)
# Content tables whose soft-deleted rows an export leaves out and an import skips.
SOFT_DELETABLE = frozenset(
    {
        "presets",
        "node_types",
        "edge_types",
        "nodes",
        "edges",
        "collections",
        "saved_views",
    }
)
USER_TABLES = (
    "presets",
    "node_types",
    "edge_types",
    "nodes",
    "media_assets",
    "collections",
    "example_installations",
    "edges",
    "collection_members",
    "media_attachments",
    "node_favourites",
    "collection_favourites",
    "source_links",
    "enrichment_links",
    "enrichment_rejected_matches",
    "enrichment_type_sources",
    "areas",
    "saved_views",
    "saved_mappings",
)
# Tables an archive made before they existed may lack; importing it adds no rows.
OPTIONAL_TABLES = frozenset(
    {
        "collection_favourites",
        "source_links",
        "enrichment_links",
        "enrichment_rejected_matches",
        "enrichment_type_sources",
        "areas",
        "saved_views",
        "saved_mappings",
    }
)
MAX_ROW_BYTES = 16 * 1024 * 1024


_PARENTS = {
    "edges": (("source_id", "nodes"), ("target_id", "nodes")),
    "collection_members": (("collection_id", "collections"), ("item_id", "nodes")),
    "node_favourites": (("node_id", "nodes"),),
    "collection_favourites": (("collection_id", "collections"),),
    "enrichment_links": (("item_id", "nodes"),),
    "enrichment_rejected_matches": (("item_id", "nodes"),),
    "enrichment_type_sources": (("type_id", "node_types"),),
}


def skip_row(name: str, row: dict[str, object], skipped: dict[str, set[str]]) -> bool:
    """Whether an incoming row is soft-deleted or hangs off a skipped one.

    Records the id of a skipped soft-deletable row, so its dependants follow.
    """
    if name in SOFT_DELETABLE and row.get("deleted_at") is not None:
        skipped[name].add(str(row.get("id")))
        return True
    if name == "media_attachments":
        # A file follows the item or connection it is on.
        parent = "edges" if row.get("target_type") == "edge" else "nodes"
        return str(row.get("target_id")) in skipped[parent]
    return any(
        str(row.get(key)) in skipped[parent] for key, parent in _PARENTS.get(name, ())
    )


def import_table_name(member_name: str, seen: set[str]) -> str:
    """Require the complete deterministic user-table dependency order."""
    expected = (
        f"data/{USER_TABLES[len(seen)]}.ndjson"
        if len(seen) < len(USER_TABLES)
        else None
    )
    if member_name != expected:
        raise CorruptBackupError("Unexpected or out-of-order user import table.")
    name = USER_TABLES[len(seen)]
    seen.add(name)
    return name


def require_all_tables(seen: set[str]) -> None:
    """Refuse an archive that lacks a content table, apart from optional ones."""
    if set(USER_TABLES) - OPTIONAL_TABLES - seen:
        raise CorruptBackupError("User archive is missing content tables.")


async def read_rows(chunks: AsyncIterator[bytes]) -> AsyncIterator[dict[str, object]]:
    """Decode one bounded row at a time without buffering a table."""
    pending = bytearray()
    row = 0
    async for chunk in chunks:
        pending.extend(chunk)
        while (end := pending.find(b"\n")) != -1:
            row += 1
            if end > MAX_ROW_BYTES:
                raise noted(
                    CorruptBackupError("User archive row exceeds the size limit."),
                    f"row {row}",
                )
            line = bytes(pending[:end])
            del pending[: end + 1]
            try:
                value: object = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise noted(
                    CorruptBackupError("Invalid user archive row."), f"row {row}"
                ) from exc
            if not isinstance(value, dict):
                raise noted(
                    CorruptBackupError("User archive rows must be objects."),
                    f"row {row}",
                )
            yield value
        if len(pending) > MAX_ROW_BYTES:
            raise CorruptBackupError("User archive row exceeds the size limit.")
    if pending:
        raise CorruptBackupError("Unterminated user archive row.")


def prepare_row(name: str, row: dict[str, object], owner_id: UUID) -> dict[str, object]:
    """Stamp ownership on owned rows and regenerate derived media fields."""
    row = dict(row)
    if name in OWNED_TABLES:
        row["owner_id"] = owner_id
    if name in ("node_favourites", "collection_favourites"):
        row["user_id"] = owner_id
    if name == "media_assets":
        row["has_thumbnail"] = False
        row["thumbnail_sha256"] = None
        row["thumbnail_width"] = None
        row["thumbnail_height"] = None
        row["thumbnail_sizes"] = []
    return row
