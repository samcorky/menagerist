"""The graph module's view of the searches collections keep."""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.collections.ports.collection_repository import CollectionRepository
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter


class CollectionStoredQueries:
    """Rewrites smart collections' definitions and collections' totals."""

    def __init__(self, collections: CollectionRepository) -> None:
        self._collections = collections

    async def rewrite(
        self, change: Callable[[Any], Any], *, scope: ContentFilter
    ) -> None:
        """Save each collection `change` alters."""
        for collection in await self._collections.list_with_stored_queries(scope=scope):
            definition = change(collection.definition)
            summary = change(collection.summary)
            if (definition, summary) == (collection.definition, collection.summary):
                continue
            with collection.changing():
                collection.definition = definition
                collection.summary = summary
            await self._collections.save(collection)


def build_command_graph_repos(session: AsyncSession) -> GraphRepos:
    """Graph repositories for commands, which may need to change stored searches."""
    collections = SqlAlchemyCollectionRepository(session)
    return replace(
        build_graph_repos(session),
        stored_queries=CollectionStoredQueries(collections),
    )
