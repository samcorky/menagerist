"""The collections module's view of graph connections: is a search usable, how many."""

from typing import TYPE_CHECKING, Annotated, Any

import structlog
from fastapi import Depends

from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.entrypoints.api.shared.clock import Today, get_today
from app.modules.collections.domain.definition_warning import DefinitionWarning
from app.modules.collections.domain.errors import InvalidDefinitionError
from app.modules.graph.application.prepare_query import (
    count_edges_matching,
    prepare_edge_query,
    utc_today,
)
from app.modules.graph.domain.query import InvalidQueryError
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


class GraphConnectionLookup:
    """Validates and counts a collection of connections as a graph edge search."""

    def __init__(self, repos: GraphRepos, *, today: Today = utc_today) -> None:
        self._repos = repos
        self._today = today

    async def check(
        self, definition: Mapping[str, Any], scope: ContentFilter
    ) -> list[DefinitionWarning]:
        """Return the stale-condition warnings, or raise `InvalidDefinitionError`."""
        try:
            _, warnings = await prepare_edge_query(
                self._repos, definition, self._today(), scope=scope
            )
        except InvalidQueryError as exc:
            message = str(exc).removeprefix(f"{exc.path}: ")
            raise InvalidDefinitionError(message, path=exc.path) from exc
        return [DefinitionWarning(path=w.path, message=w.message) for w in warnings]

    async def count_matching(
        self, definition: Mapping[str, Any], scope: ContentFilter, *, cap: int | None
    ) -> tuple[int, bool]:
        """Return how many connections in `scope` match, and if capped.

        A definition that can no longer be read counts as `(0, False)` and is logged.
        """
        try:
            return await count_edges_matching(
                self._repos, definition, scope, cap=cap, today=self._today
            )
        except InvalidQueryError as exc:
            logger.warning("stored collection definition unreadable", error=str(exc))
            return 0, False


async def get_connection_lookup(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    today: Annotated[Today, Depends(get_today)],
) -> AsyncIterator[GraphConnectionLookup]:
    """Yield the connection lookup, backed by a read session on the graph tables."""
    async with session_factory() as session:
        yield GraphConnectionLookup(build_search_graph_repos(session), today=today)
