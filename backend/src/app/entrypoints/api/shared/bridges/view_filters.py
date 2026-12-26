"""The views module's view of graph queries: is a saved filter usable."""

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.modules.graph.application.validate_query import (
    ValidateQuery,
    ValidateQueryQuery,
)
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.views.domain.errors import InvalidViewError
from app.modules.views.domain.view_warning import ViewWarning
from app.platform.database import get_session_factory
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter


class GraphFilterChecker:
    """Validates a view's filter as a graph search query."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def check(
        self, query: Mapping[str, Any], scope: ContentFilter
    ) -> list[ViewWarning]:
        """Return the stale-condition warnings, or raise `InvalidViewError`."""
        try:
            # The actor is immaterial: the collections it may name follow `scope`.
            result = await ValidateQuery(self._repos, get_access_guard()).handle(
                ValidateQueryQuery(query=query, scope=scope), SYSTEM_ACTOR
            )
        except InvalidQueryError as exc:
            raise InvalidViewError(str(exc)) from exc
        return [ViewWarning(path=w.path, message=w.message) for w in result.warnings]


async def get_filter_checker(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[GraphFilterChecker]:
    """Yield the filter checker, backed by a read session on the graph tables."""
    async with session_factory() as session:
        yield GraphFilterChecker(build_search_graph_repos(session))
