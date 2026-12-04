"""List the changes recorded for one item, newest first."""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.history import HistoryEntry
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, PagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class HistorySort(StrEnum):
    """What a history can be sorted by: when each change happened."""

    CREATED_AT = "created_at"


@dataclass(kw_only=True)
class ListNodeHistoryQuery(PagedQuery[HistorySort]):
    """Request for a page of an item's history, newest first unless asked otherwise."""

    node_id: uuid.UUID
    order: SortOrder = SortOrder.DESC


class ListNodeHistory(
    QueryHandler[GraphRepos, ListNodeHistoryQuery, Page[HistoryEntry]]
):
    """An item's own changes and its connections', for whoever can see the item."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    async def _handle(
        self, query: ListNodeHistoryQuery, actor: Actor
    ) -> Page[HistoryEntry]:
        """Check the item is visible, then read one page of what concerns it."""
        scope = self.scope(actor)
        if await self._repos.nodes.get(query.node_id, scope=scope) is None:
            raise NodeNotFoundError(f"Node {query.node_id} not found")
        if self._repos.history is None:
            return Page(items=[], total=0)
        page = await self._repos.history.page_for_item(
            query.node_id, scope=scope, page=query.page_request(HistorySort.CREATED_AT)
        )
        logger.debug("item history listed", count=len(page.items))
        return page
