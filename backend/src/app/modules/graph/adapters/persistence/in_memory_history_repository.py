"""In-memory `HistoryRepository`."""

from typing import TYPE_CHECKING

from app.shared_kernel.paging import page_rows, timestamp_value

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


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

    async def page_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[HistoryEntry]:
        """One page of the entries concerning the item."""
        return page_rows(
            await self.list_for_item(item_id, scope=scope),
            page,
            id_of=lambda entry: entry.id,
            values={"created_at": lambda entry: timestamp_value(entry.at)},
        )

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning the item."""
        self._entries = [e for e in self._entries if item_id not in e.item_ids]
