"""The enrichment module's view of the graph: item types and each item's type."""

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.graph.adapters.api.dependencies import get_graph_repos
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.domain.type_settings import effective_settings
from app.modules.graph.ports.unit_of_work import GraphRepos  # noqa: TC001

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.domain.node_type import NodeType
    from app.shared_kernel.content_filter import ContentFilter


def _live_keys(schema: dict[str, Any] | None) -> set[str]:
    """The keys of the fields a schema defines and has not archived."""
    if not schema:
        return set()
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return set()
    return set(properties) - archived_keys(schema)


class GraphItemTypes:
    """Reads item types and items through the graph repositories."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def _ref(self, node_type: NodeType, scope: ContentFilter) -> TypeRef:
        parent = (
            await self._repos.node_types.get_by_slug(node_type.parent, scope=scope)
            if node_type.parent
            else None
        )
        return TypeRef(
            id=node_type.id,
            slug=str(node_type.slug),
            parent_id=parent.id if parent else None,
            field_keys=frozenset(
                _live_keys(node_type.attributes_schema)
                | _live_keys(parent.attributes_schema if parent else None)
            ),
            enrich_pictures=effective_settings(
                node_type.settings, parent.settings if parent else None
            ).enrich_pictures,
        )

    async def get(self, type_id: uuid.UUID, *, scope: ContentFilter) -> TypeRef | None:
        """Return the type, or `None` if it is missing, deleted or not in `scope`."""
        node_type = await self._repos.node_types.get(type_id, scope=scope)
        return None if node_type is None else await self._ref(node_type, scope)

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the type of the item, or `None` if the item cannot be seen."""
        node = await self._repos.nodes.get(item_id, scope=scope)
        if node is None:
            return None
        if node.type is None:
            return ItemType(type=None)
        node_type = await self._repos.node_types.get_by_slug(node.type, scope=scope)
        return ItemType(
            type=None if node_type is None else await self._ref(node_type, scope)
        )


class SessionItemTypes:
    """`GraphItemTypes` over a session of its own for each lookup, for the worker."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def get(self, type_id: uuid.UUID, *, scope: ContentFilter) -> TypeRef | None:
        """Return the type, or `None` if it is missing or not in `scope`."""
        async with self._factory() as session:
            return await GraphItemTypes(build_graph_repos(session)).get(
                type_id, scope=scope
            )

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the type of the item, or `None` if the item cannot be seen."""
        async with self._factory() as session:
            return await GraphItemTypes(build_graph_repos(session)).of_item(
                item_id, scope=scope
            )


def get_enrichment_item_types(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
) -> GraphItemTypes:
    """Provide the type lookup for a request."""
    return GraphItemTypes(repos)
