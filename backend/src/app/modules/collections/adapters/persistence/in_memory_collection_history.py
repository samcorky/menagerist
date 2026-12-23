import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

from app.modules.collections.domain.collection_history import (
    CollectionChange,
    CollectionHistoryEntry,
)
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest


class InMemoryCollectionHistory:
    """Keeps recorded changes in a list, for tests."""

    def __init__(self) -> None:
        self.recorded: list[tuple[CollectionChange, Actor]] = []
        self._ids: dict[int, uuid.UUID] = {}

    async def record(self, change: CollectionChange, actor: Actor) -> None:
        """Remember the change."""
        self._ids[id(change)] = uuid.uuid7()
        self.recorded.append((change, actor))

    async def page(
        self, collection_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[CollectionHistoryEntry]:
        """The collection's entries in `scope`, newest first, on one page."""
        entries = [
            self._entry(change, actor)
            for change, actor in reversed(self.recorded)
            if change.collection_id == collection_id and scope.covers(change.owner_id)
        ]
        return Page(items=[replace(e) for e in entries], total=len(entries))

    async def get(
        self, collection_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionHistoryEntry | None:
        """The entry, when it is about the collection and in `scope`."""
        for change, actor in self.recorded:
            entry = self._entry(change, actor)
            if (
                entry.id == entry_id
                and change.collection_id == collection_id
                and scope.covers(change.owner_id)
            ):
                return entry
        return None

    def _entry(self, change: CollectionChange, actor: Actor) -> CollectionHistoryEntry:
        return CollectionHistoryEntry(
            id=self._ids[id(change)],
            collection_id=change.collection_id,
            action=change.action,
            actor_id=actor.id,
            via_token=actor.grants is not None,
            cause=change.cause,
            run_id=change.run_id,
            changes=change.changes,
            at=change.at,
            undoes=change.undoes,
        )

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Forget the collection's entries."""
        self.recorded = [
            pair for pair in self.recorded if pair[0].collection_id != collection_id
        ]
