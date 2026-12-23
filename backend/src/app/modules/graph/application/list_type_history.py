"""List the changes recorded for one item type or connection type, newest first."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.list_node_history import HistorySort
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.errors import EdgeTypeNotFoundError, NodeTypeNotFoundError
from app.modules.graph.domain.history import HistoryEntry, SubjectKind
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, PagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class ListTypeHistoryQuery(PagedQuery[HistorySort]):
    """Request for a page of a type's history, newest first unless asked otherwise."""

    subject_kind: SubjectKind
    type_id: uuid.UUID
    order: SortOrder = SortOrder.DESC


class ListTypeHistory(
    QueryHandler[GraphRepos, ListTypeHistoryQuery, Page[HistoryEntry]]
):
    """A type's own changes, for whoever can read the type."""

    access: ClassVar[Access] = Content(GraphPermission.TYPE_READ)

    async def _handle(
        self, query: ListTypeHistoryQuery, actor: Actor
    ) -> Page[HistoryEntry]:
        """Check the type is visible, then read one page of what concerns it."""
        scope = self.scope(actor)
        if query.subject_kind is SubjectKind.NODE_TYPE:
            if await self._repos.node_types.get(query.type_id, scope=scope) is None:
                raise NodeTypeNotFoundError(f"NodeType {query.type_id} not found")
        elif await self._repos.edge_types.get(query.type_id, scope=scope) is None:
            raise EdgeTypeNotFoundError(f"Edge type {query.type_id} not found")
        if self._repos.history is None:
            return Page(items=[], total=0)
        page = await self._repos.history.page_for_subject(
            query.subject_kind,
            query.type_id,
            scope=scope,
            page=query.page_request(HistorySort.CREATED_AT),
        )
        logger.debug("type history listed", count=len(page.items))
        return page
