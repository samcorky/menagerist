from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.domain.view import View
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, SearchedPagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class DeletedViewSort(StrEnum):
    """What the deleted views can be sorted by: fields of the response."""

    DELETED_AT = "deleted_at"
    NAME = "name"


@dataclass(kw_only=True)
class ListDeletedViewsQuery(SearchedPagedQuery[DeletedViewSort]):
    """Request for a page of deleted views, newest deleted first unless told."""

    order: SortOrder = SortOrder.DESC


class ListDeletedViews(QueryHandler[ViewsRepos, ListDeletedViewsQuery, Page[View]]):
    """List the caller's deleted views, newest deleted first."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_READ)

    async def _handle(self, query: ListDeletedViewsQuery, actor: Actor) -> Page[View]:
        """Return a page of deleted views after `query.after`."""
        page = await self._repos.views.list_deleted(
            scope=self.scope(actor),
            page=query.page_request(DeletedViewSort.DELETED_AT),
            q=query.q,
        )
        logger.debug("deleted views listed", count=len(page.items), total=page.total)
        return page
