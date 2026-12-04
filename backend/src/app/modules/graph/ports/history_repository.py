"""Port for the record of changes to items and connections."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.content_filter import ContentFilter


class HistoryRepository(Protocol):
    """Keeps history entries. Entries are added and purged, never changed."""

    async def add(self, entry: HistoryEntry) -> None:
        """Add one entry, in the same transaction as the change it records."""
        ...

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` concerning the item, newest first."""
        ...

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning an item that is deleted for good."""
        ...
