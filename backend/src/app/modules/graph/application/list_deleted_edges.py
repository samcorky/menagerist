import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.edge import Edge
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, SearchedPagedQuery, SortOrder

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


class DeletedEdgeSort(StrEnum):
    """What the removed connections can be sorted by: fields of the response."""

    DELETED_AT = "deleted_at"


@dataclass(kw_only=True)
class ListDeletedEdgesQuery(SearchedPagedQuery[DeletedEdgeSort]):
    """Request for a page of removed connections, newest removed first unless told."""

    order: SortOrder = SortOrder.DESC


@dataclass(frozen=True, kw_only=True)
class ConnectionEnd:
    """The item at one end of a removed connection.

    `name` is None where the item no longer exists or the caller cannot see it.
    """

    id: uuid.UUID
    name: str | None
    deleted: bool


@dataclass(frozen=True, kw_only=True)
class DeletedEdge:
    """A removed connection with the items it joined."""

    edge: Edge
    source: ConnectionEnd
    target: ConnectionEnd


async def connection_end(
    repos: GraphRepos, node_id: uuid.UUID, scope: ContentFilter
) -> ConnectionEnd:
    """The item at one end, live or in Recently deleted."""
    node: Node | None = await repos.nodes.get(node_id, scope=scope)
    if node is not None:
        return ConnectionEnd(id=node_id, name=node.name, deleted=False)
    node = await repos.nodes.get_deleted(node_id, scope=scope)
    name = None if node is None else node.name
    return ConnectionEnd(id=node_id, name=name, deleted=True)


class ListDeletedEdges(
    QueryHandler[GraphRepos, ListDeletedEdgesQuery, Page[DeletedEdge]]
):
    """List the caller's removed connections, newest removed first."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    async def _handle(
        self, query: ListDeletedEdgesQuery, actor: Actor
    ) -> Page[DeletedEdge]:
        """Return a page of removed connections after `query.after`."""
        scope = self.scope(actor)
        page = await self._repos.edges.list_deleted(
            scope=scope,
            page=query.page_request(DeletedEdgeSort.DELETED_AT),
            q=query.q,
        )
        items = [
            DeletedEdge(
                edge=edge,
                source=await connection_end(self._repos, edge.source_id, scope),
                target=await connection_end(self._repos, edge.target_id, scope),
            )
            for edge in page.items
        ]
        return Page(items=items, next=page.next, total=page.total)
