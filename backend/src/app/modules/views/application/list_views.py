from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, SearchedPagedQuery

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class ViewSort(StrEnum):
    """What views can be sorted by: fields of the response."""

    NAME = "name"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"


@dataclass(kw_only=True)
class ListViewsQuery(SearchedPagedQuery[ViewSort]):
    """Request for a page of views, optionally of one kind."""

    kind: ViewKind | None = None


class ListViews(QueryHandler[ViewsRepos, ListViewsQuery, Page[View]]):
    """List the caller's views. Their filters are not checked: `GetView` does that."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_READ)

    async def _handle(self, query: ListViewsQuery, actor: Actor) -> Page[View]:
        """Return a page of views after `query.after`."""
        page = await self._repos.views.list(
            scope=self.scope(actor),
            page=query.page_request(),
            q=query.q,
            kind=query.kind,
        )
        logger.debug("views listed", count=len(page.items), total=page.total)
        return page
