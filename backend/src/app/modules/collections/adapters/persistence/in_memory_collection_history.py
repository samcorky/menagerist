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

    async def record(self, change: CollectionChange, actor: Actor) -> None:
        """Remember the change."""
        self.recorded.append((change, actor))

    async def page(
        self, collection_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[CollectionHistoryEntry]:
        """The collection's entries in `scope`, newest first, on one page."""
        entries = [
            CollectionHistoryEntry(
                id=uuid.uuid7(),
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
            for change, actor in reversed(self.recorded)
            if change.collection_id == collection_id and scope.covers(change.owner_id)
        ]
        return Page(items=[replace(e) for e in entries], total=len(entries))

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Forget the collection's entries."""
        self.recorded = [
            pair for pair in self.recorded if pair[0].collection_id != collection_id
        ]
