"""Port for the record of changes to items and connections."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from app.modules.graph.domain.history import ChangeCount, HistoryEntry, SubjectKind
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class HistoryRepository(Protocol):
    """Keeps history entries. Entries are added and purged, never changed."""

    async def add(self, entry: HistoryEntry) -> None:
        """Add one entry, in the same transaction as the change it records."""
        ...

    async def get(
        self, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> HistoryEntry | None:
        """One entry in `scope`, or `None`."""
        ...

    async def list_for_run(
        self, run_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` made in one bulk run, oldest first."""
        ...

    async def has_run(self, run_id: uuid.UUID, *, scope: ContentFilter) -> bool:
        """Whether any entry in `scope` was made in the run."""
        ...

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` concerning the item, newest first."""
        ...

    async def page_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[HistoryEntry]:
        """One page of the entries in `scope` concerning the item, by `created_at`."""
        ...

    async def page_for_subject(
        self,
        subject_kind: SubjectKind,
        subject_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
    ) -> Page[HistoryEntry]:
        """One page of the entries in `scope` about one definition, by `created_at`."""
        ...

    async def count_news_since(
        self, *, scope: ContentFilter, since: datetime
    ) -> builtins.list[ChangeCount]:
        """How many items changed after `since` in ways the person did not make.

        Grouped by kind, cause and whether a token made it, over item entries only;
        an item counts once for each group it appears in. Their own edits are left out.
        """
        ...

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning an item that is deleted for good."""
        ...

    async def purge_for_subject(self, subject_id: uuid.UUID) -> None:
        """Remove every entry about a definition that is deleted for good."""
        ...
