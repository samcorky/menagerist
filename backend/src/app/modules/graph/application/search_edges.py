"""Search connections with the same condition tree as items."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_edge_query, utc_today
from app.modules.graph.application.query_cursor import decode_cursor, encode_cursor
from app.modules.graph.application.search_nodes import (
    MAX_LIMIT,
    TOTAL_CAP,
    check_cursor_types,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.query import Cursor, InvalidQueryError, QueryWarning
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard

logger = structlog.get_logger()


@dataclass(kw_only=True)
class SearchEdgesQuery:
    """A condition tree (as JSON), a page size and an optional cursor."""

    query: Mapping[str, Any]
    limit: int = 50
    cursor: str | None = None
    node_id: uuid.UUID | None = None


@dataclass(frozen=True)
class SearchEdgesResult:
    """One page of matching connections, the total, where to resume, and stale parts.

    `total` is exact up to the cap; when `total_capped` it is a lower bound.
    """

    edges: list[Edge]
    total: int
    total_capped: bool
    next_cursor: str | None
    warnings: list[QueryWarning]


class SearchEdges(QueryHandler[GraphRepos, SearchEdgesQuery, SearchEdgesResult]):
    """Search connections by their fields, ordered and paged by keyset."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
        total_cap: int = TOTAL_CAP,
    ) -> None:
        super().__init__(repos, guard)
        self._today = today
        self._total_cap = total_cap

    async def _handle(self, query: SearchEdgesQuery, actor: Actor) -> SearchEdgesResult:
        """Return a page of matching connections.

        Raises:
            InvalidQueryError: For a malformed query, limit or cursor, a condition
                about anything but a connection's fields, or an operator or value
                that does not fit a field.
        """
        if not 1 <= query.limit <= MAX_LIMIT:
            raise InvalidQueryError(
                f"The limit must be 1 to {MAX_LIMIT}.", path="limit"
            )
        scope = self.scope(actor)
        resolved, warnings = await prepare_edge_query(
            self._repos, query.query, self._today(), scope=scope
        )
        after: Cursor | None = None
        if query.cursor is not None:
            after = decode_cursor(query.cursor, sort_count=len(resolved.query.sort))
            check_cursor_types(after, resolved.query.sort, resolved.detail_kinds)
        hits = await self._repos.edges.search(
            scope=scope,
            resolved=resolved,
            after=after,
            limit=query.limit + 1,
            node_id=query.node_id,
        )
        # One past the cap tells "exactly the cap" from "more than the cap".
        counted = await self._repos.edges.search_count(
            scope=scope,
            resolved=resolved,
            limit=self._total_cap + 1,
            node_id=query.node_id,
        )
        page = hits[: query.limit]
        next_cursor = None
        if len(hits) > query.limit:
            last = page[-1]
            next_cursor = encode_cursor(
                Cursor(sort_values=last.sort_values, id=last.edge.id)
            )
        logger.debug("edges searched", count=len(page))
        return SearchEdgesResult(
            edges=[hit.edge for hit in page],
            total=min(counted, self._total_cap),
            total_capped=counted > self._total_cap,
            next_cursor=next_cursor,
            warnings=warnings,
        )
