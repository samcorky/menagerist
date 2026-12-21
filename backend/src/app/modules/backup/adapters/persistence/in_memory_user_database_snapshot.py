from typing import TYPE_CHECKING

from app.modules.backup.adapters.persistence.row_codec import encode_row
from app.modules.backup.adapters.persistence.user_transfer_rows import (
    OWNED_TABLES,
    SOFT_DELETABLE,
    USER_TABLES,
)
from app.modules.backup.adapters.storage.in_memory_backup_reader import (
    InMemoryBackupReader,
)
from app.modules.backup.domain.errors import CorruptBackupError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from app.modules.backup.ports.archive_member import ArchiveMember
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryUserDatabaseSnapshot:
    """Owner-filtered content, soft-deleted rows left out."""

    def __init__(
        self, revision: str, tables: dict[str, list[dict[str, object]]]
    ) -> None:
        self.revision, self.tables = revision, tables

    async def schema_revision(self) -> str:
        """Return the configured source revision."""
        return self.revision

    def export(self, *, scope: ContentFilter) -> AsyncGenerator[ArchiveMember]:
        """Filter child rows through both their owner and content targets."""
        if scope.user_id is None:
            raise CorruptBackupError("User export requires one owner.")
        selected = {
            name: [
                row
                for row in self.tables.get(name, [])
                if str(row.get("owner_id")) == str(scope.user_id)
                and (name not in SOFT_DELETABLE or row.get("deleted_at") is None)
            ]
            for name in OWNED_TABLES
        }
        nodes = {str(row["id"]) for row in selected["nodes"]}
        collections = {str(row["id"]) for row in selected["collections"]}
        assets = {str(row["id"]) for row in selected["media_assets"]}
        selected["edges"] = [
            row
            for row in selected["edges"]
            if str(row.get("source_id")) in nodes and str(row.get("target_id")) in nodes
        ]
        selected["collection_members"] = [
            row
            for row in self.tables.get("collection_members", [])
            if str(row.get("collection_id")) in collections
            and str(row.get("item_id")) in nodes
        ]
        edge_ids = {str(row.get("id")) for row in selected["edges"]}
        selected["media_attachments"] = [
            row
            for row in self.tables.get("media_attachments", [])
            if str(row.get("asset_id")) in assets
            and (
                (
                    row.get("target_type") == "node"
                    and str(row.get("target_id")) in nodes
                )
                or (
                    row.get("target_type") == "edge"
                    and str(row.get("target_id")) in edge_ids
                )
            )
        ]
        # A link to an item the export leaves out (soft-deleted) would dangle.
        selected["enrichment_links"] = [
            row
            for row in selected["enrichment_links"]
            if str(row.get("item_id")) in nodes
        ]
        selected["enrichment_rejected_matches"] = [
            row
            for row in selected["enrichment_rejected_matches"]
            if str(row.get("item_id")) in nodes
        ]
        types = {str(row["id"]) for row in selected["node_types"]}
        selected["enrichment_type_sources"] = [
            row
            for row in selected["enrichment_type_sources"]
            if str(row.get("type_id")) in types
        ]
        selected["node_favourites"] = [
            row
            for row in self.tables.get("node_favourites", [])
            if str(row.get("user_id")) == str(scope.user_id)
            and str(row.get("node_id")) in nodes
        ]
        selected["collection_favourites"] = [
            row
            for row in self.tables.get("collection_favourites", [])
            if str(row.get("user_id")) == str(scope.user_id)
            and str(row.get("collection_id")) in collections
        ]
        return InMemoryBackupReader(
            {
                f"data/{name}.ndjson": b"".join(
                    encode_row(row) for row in selected[name]
                )
                for name in USER_TABLES
            }
        ).members()
