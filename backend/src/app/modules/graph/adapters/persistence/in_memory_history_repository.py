"""In-memory `HistoryRepository`."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryHistoryRepository:
    """List-backed `HistoryRepository` for tests and the in-memory adapter."""

    def __init__(self) -> None:
        self._entries: builtins.list[HistoryEntry] = []

    async def add(self, entry: HistoryEntry) -> None:
        """Add one entry."""
        self._entries.append(entry)

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` concerning the item, newest first."""
        found = [
            entry
            for entry in self._entries
            if item_id in entry.item_ids and scope.covers(entry.owner_id)
        ]
        return sorted(found, key=lambda entry: (entry.at, entry.id), reverse=True)

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning the item."""
        self._entries = [e for e in self._entries if item_id not in e.item_ids]
