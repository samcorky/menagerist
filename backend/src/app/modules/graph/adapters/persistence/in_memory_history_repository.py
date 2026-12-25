"""In-memory `HistoryRepository`."""

from typing import TYPE_CHECKING

from app.modules.graph.domain.history import (
    ChangeCause,
    ChangeCount,
    HistoryKind,
    SubjectKind,
    is_news,
)
from app.shared_kernel.paging import page_rows, timestamp_value

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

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

    async def get(
        self, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> HistoryEntry | None:
        """One entry in `scope`, or `None`."""
        return next(
            (
                entry
                for entry in self._entries
                if entry.id == entry_id and scope.covers(entry.owner_id)
            ),
            None,
        )

    async def list_for_run(
        self, run_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` of one bulk run or one group, oldest first."""
        found = [
            entry
            for entry in self._entries
            if run_id in (entry.run_id, entry.group_id) and scope.covers(entry.owner_id)
        ]
        return sorted(found, key=lambda entry: (entry.at, entry.id))

    async def has_run(self, run_id: uuid.UUID, *, scope: ContentFilter) -> bool:
        """Whether any entry in `scope` was made in the run."""
        return any(
            entry.run_id == run_id and scope.covers(entry.owner_id)
            for entry in self._entries
        )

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

    async def page_for_subject(
        self,
        subject_kind: SubjectKind,
        subject_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
    ) -> Page[HistoryEntry]:
        """One page of the entries about one definition."""
        found = sorted(
            (
                entry
                for entry in self._entries
                if entry.subject_kind is subject_kind
                and entry.subject_id == subject_id
                and scope.covers(entry.owner_id)
            ),
            key=lambda entry: (entry.at, entry.id),
            reverse=True,
        )
        return page_rows(
            found,
            page,
            id_of=lambda entry: entry.id,
            values={"created_at": lambda entry: timestamp_value(entry.at)},
        )

    async def count_news_since(
        self, *, scope: ContentFilter, since: datetime
    ) -> builtins.list[ChangeCount]:
        """How many items changed after `since` in ways the person did not make."""
        groups: dict[tuple[str, str, bool], set[uuid.UUID]] = {}
        for entry in self._entries:
            if (
                entry.subject_kind is SubjectKind.ITEM
                and entry.at > since
                and scope.covers(entry.owner_id)
                and is_news(entry.cause, entry.run_id, via_token=entry.via_token)
            ):
                key = (entry.kind.value, entry.cause.value, entry.via_token)
                groups.setdefault(key, set()).add(entry.subject_id)
        return [
            ChangeCount(
                kind=HistoryKind(kind),
                cause=ChangeCause(cause),
                via_token=via_token,
                items=len(ids),
            )
            for (kind, cause, via_token), ids in sorted(groups.items())
        ]

    async def purge_for_subject(self, subject_id: uuid.UUID) -> None:
        """Remove every entry about the definition."""
        self._entries = [e for e in self._entries if e.subject_id != subject_id]

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning the item."""
        self._entries = [e for e in self._entries if item_id not in e.item_ids]
