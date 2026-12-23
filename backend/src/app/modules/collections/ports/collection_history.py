from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.collections.domain.collection_history import (
        CollectionChange,
        CollectionHistoryEntry,
    )
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class CollectionHistory(Protocol):
    """Records and reads a collection's changes in the shared history.

    It is built over the same session as the change, so the entry commits or rolls
    back with it.
    """

    async def record(self, change: CollectionChange, actor: Actor) -> None:
        """Add an entry for the change."""
        ...

    async def page(
        self, collection_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[CollectionHistoryEntry]:
        """One page of the collection's entries in `scope`, newest first."""
        ...

    async def get(
        self, collection_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionHistoryEntry | None:
        """One entry about the collection in `scope`, or `None`."""
        ...

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Remove every entry of a collection that is deleted for good."""
        ...
