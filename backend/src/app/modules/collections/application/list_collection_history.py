"""List the changes recorded for one collection, newest first."""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.collections.application.permissions import CollectionPermission
from app.modules.collections.domain.collection_history import CollectionHistoryEntry
from app.modules.collections.domain.errors import CollectionNotFoundError
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, PagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class CollectionHistorySort(StrEnum):
    """What a collection's history can be sorted by: when each change happened."""

    CREATED_AT = "created_at"


@dataclass(kw_only=True)
class ListCollectionHistoryQuery(PagedQuery[CollectionHistorySort]):
    """Request for a page of a collection's history, newest first unless asked."""

    collection_id: uuid.UUID
    order: SortOrder = SortOrder.DESC


class ListCollectionHistory(
    QueryHandler[
        CollectionsRepos, ListCollectionHistoryQuery, Page[CollectionHistoryEntry]
    ]
):
    """A collection's own changes, for whoever can read the collection."""

    access: ClassVar[Access] = Content(CollectionPermission.COLLECTION_READ)

    async def _handle(
        self, query: ListCollectionHistoryQuery, actor: Actor
    ) -> Page[CollectionHistoryEntry]:
        """Check the collection is visible, then read one page of what concerns it."""
        scope = self.scope(actor)
        if await self._repos.collections.get(query.collection_id, scope=scope) is None:
            raise CollectionNotFoundError(f"Collection {query.collection_id} not found")
        if self._repos.history is None:
            return Page(items=[], total=0)
        page = await self._repos.history.page(
            query.collection_id,
            scope=scope,
            page=query.page_request(CollectionHistorySort.CREATED_AT),
        )
        logger.debug("collection history listed", count=len(page.items))
        return page
