"""List the ids of every item a condition tree matches, however many."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_query, utc_today
from app.modules.graph.domain.query import Cursor
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date

    from app.shared_kernel.access_guard import AccessGuard

_PAGE = 500


@dataclass(kw_only=True)
class ListMatchingItemIdsQuery:
    """A condition tree (as JSON), as `SearchNodes` takes it."""

    query: Mapping[str, Any]


class ListMatchingItemIds(
    QueryHandler[GraphRepos, ListMatchingItemIdsQuery, list[uuid.UUID]]
):
    """Return the id of each item the query matches, in the query's order.

    For work that takes a whole set, such as an export: unlike `SearchNodes` it has no
    page, no total and nothing drawn for a card, only the ids.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
    ) -> None:
        super().__init__(repos, guard)
        self._today = today

    async def _handle(
        self, query: ListMatchingItemIdsQuery, actor: Actor
    ) -> list[uuid.UUID]:
        """Read the matches a page at a time until there are no more.

        Raises:
            InvalidQueryError: For a malformed query, or an operator or value that
                does not fit a field.
        """
        scope = self.scope(actor)
        resolved, _ = await prepare_query(
            self._repos, query.query, self._today(), scope=scope
        )
        found: list[uuid.UUID] = []
        after: Cursor | None = None
        while True:
            hits = await self._repos.nodes.search(
                scope=scope, resolved=resolved, after=after, limit=_PAGE + 1
            )
            page = hits[:_PAGE]
            found.extend(hit.node.id for hit in page)
            if len(hits) <= _PAGE:
                return found
            last = page[-1]
            after = Cursor(sort_values=last.sort_values, id=last.node.id)
