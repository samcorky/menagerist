"""Reading the connections between items from the graph, for enrichment."""

from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

# Connections read at a time for one item.
_PAGE = 500


class GraphItemConnections:
    """Reads which items are connected to one, through the graph repositories."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def connected(
        self,
        item_id: uuid.UUID,
        among: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> set[uuid.UUID]:
        """Return which of `among` the item is connected to, in either direction."""
        wanted = set(among)
        found: set[uuid.UUID] = set()
        after: uuid.UUID | None = None
        while True:
            edges = await self._repos.edges.list_for_node(
                item_id, scope=scope, after=after, limit=_PAGE
            )
            for edge in edges:
                other = edge.target_id if edge.source_id == item_id else edge.source_id
                if other in wanted:
                    found.add(other)
            if len(edges) < _PAGE or found == wanted:
                return found
            after = edges[-1].id


class SessionItemConnections:
    """`GraphItemConnections` over a session for each lookup, for the worker."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def connected(
        self,
        item_id: uuid.UUID,
        among: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> set[uuid.UUID]:
        """Return which of `among` the item is connected to."""
        async with self._factory() as session:
            return await GraphItemConnections(build_graph_repos(session)).connected(
                item_id, among, scope=scope
            )
