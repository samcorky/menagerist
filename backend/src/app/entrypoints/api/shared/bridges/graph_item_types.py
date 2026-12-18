"""Reading item types and each item's type from the graph, for enrichment.

Kept apart from its request dependency so the graph's own dependencies can use it
without importing themselves.
"""

from typing import TYPE_CHECKING, Any

from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.domain.type_settings import effective_settings

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Sequence

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.domain.node_type import NodeType
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

# Items read from the graph at a time, when a pass works through everyone's.
_PAGE = 500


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

    async def lineages(
        self, item_ids: Sequence[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, tuple[uuid.UUID, ...]]:
        """Return each item's type id and its parent's, reading each type once."""
        slugs = await self._repos.nodes.types_of(item_ids, scope=scope)
        refs: dict[str, tuple[uuid.UUID, ...]] = {}
        for slug in set(slugs.values()):
            node_type = await self._repos.node_types.get_by_slug(slug, scope=scope)
            if node_type is None:
                continue
            ref = await self._ref(node_type, scope)
            refs[slug] = (ref.id, *([ref.parent_id] if ref.parent_id else []))
        return {item_id: refs[slug] for item_id, slug in slugs.items() if slug in refs}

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

    async def owned_items_of(
        self, type_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item of these types or their subtypes, by item id."""
        slugs: set[str] = set()
        for type_id in type_ids:
            node_type = await self._repos.node_types.get(type_id, scope=scope)
            if node_type is None:
                continue
            slugs.add(str(node_type.slug))
            slugs.update(
                str(sub.slug)
                for sub in await self._repos.node_types.list_subtypes(
                    str(node_type.slug), scope=scope
                )
            )
        if not slugs:
            return []
        found: list[tuple[uuid.UUID, uuid.UUID]] = []
        after: uuid.UUID | None = None
        while page := await self._repos.nodes.list(
            scope=scope, after=after, limit=_PAGE, type=slugs
        ):
            found.extend(
                (node.owner_id, node.id) for node in page if node.owner_id is not None
            )
            after = page[-1].id
        return found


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

    async def lineages(
        self, item_ids: Sequence[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, tuple[uuid.UUID, ...]]:
        """Return each item's type id and its parent's."""
        async with self._factory() as session:
            return await GraphItemTypes(build_graph_repos(session)).lineages(
                item_ids, scope=scope
            )

    async def owned_items_of(
        self, type_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item of these types or their subtypes."""
        async with self._factory() as session:
            return await GraphItemTypes(build_graph_repos(session)).owned_items_of(
                type_ids, scope=scope
            )

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the type of the item, or `None` if the item cannot be seen."""
        async with self._factory() as session:
            return await GraphItemTypes(build_graph_repos(session)).of_item(
                item_id, scope=scope
            )
