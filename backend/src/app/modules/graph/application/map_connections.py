"""The items around one, or those a search finds, and the connections between them."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any, ClassVar, Final

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_query, utc_today
from app.modules.graph.application.type_catalogue import load_edge_types
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import (
    InvalidQueryError,
    QueryWarning,
    ResolvedQuery,
)
from app.modules.graph.ports.item_covers import ItemCovers  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

# More than this is a tangle on any screen, and slow to lay out on a phone.
MAX_ITEMS: Final = 500
MAX_CONNECTIONS: Final = 2000
MAX_STEPS: Final = 3


@dataclass(kw_only=True)
class MapConnectionsQuery:
    """What to show: around `start`, or with none, the items the query matches.

    With no start and no condition that is everything, the most connected first.

    `relationships` keeps connections of those types and their subtypes; `None` keeps
    all. The query (a condition tree as JSON) also says which items may be shown
    around a start.
    """

    query: Mapping[str, Any]
    start: uuid.UUID | None = None
    steps: int = 1
    relationships: frozenset[str] | None = None
    limit: int = MAX_ITEMS


@dataclass(frozen=True, kw_only=True)
class MappedItem:
    """An item on the map: how far from the start, and all the connections it has."""

    node: Node
    steps: int | None
    connections: int


@dataclass(frozen=True, kw_only=True)
class MapConnectionsResult:
    """The items, nearest first, and the connections between them.

    `truncated` says that some items or connections were left out for the limits.
    """

    items: list[MappedItem]
    connections: list[Edge]
    truncated: bool
    warnings: list[QueryWarning]
    covers: dict[uuid.UUID, str] = field(default_factory=dict)


class MapConnections(
    QueryHandler[GraphRepos, MapConnectionsQuery, MapConnectionsResult]
):
    """Find the items to draw and the connections that join them.

    From a start it goes one step at a time, whatever the connection's type and
    direction, so what is left out at the limit is always the furthest away.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
        item_covers: ItemCovers | None = None,
    ) -> None:
        super().__init__(repos, guard)
        self._item_covers = item_covers
        self._today = today

    async def _handle(
        self, query: MapConnectionsQuery, actor: Actor
    ) -> MapConnectionsResult:
        """Return the items and their connections.

        Raises:
            InvalidQueryError: For a malformed query, or steps or limit out of range.
            NodeNotFoundError: If the start is not one of the caller's live items.
        """
        _check(query)
        scope = self.scope(actor)
        resolved, warnings = await prepare_query(
            self._repos, query.query, self._today(), scope=scope
        )
        relationships, unknown = await self._types(query.relationships, scope)
        if query.start is not None:
            steps, more = await self._around(
                query.start, query, resolved, relationships, scope
            )
        elif resolved.query.where is not None:
            steps, more = await self._matching(query.limit, resolved, scope)
        else:
            ids = await self._repos.nodes.most_connected(
                scope=scope, limit=query.limit + 1, relationships=relationships
            )
            steps = dict.fromkeys(ids[: query.limit])
            more = len(ids) > query.limit
        items = await self._items(steps, scope)
        edges, cut = await self._joining(items, scope, relationships)
        logger.debug("connections mapped", items=len(items), connections=len(edges))
        return MapConnectionsResult(
            items=items,
            connections=edges,
            truncated=more or cut,
            warnings=[*warnings, *unknown],
            covers=await self._covers([item.node.id for item in items], actor),
        )

    async def _joining(
        self,
        items: list[MappedItem],
        scope: ContentFilter,
        relationships: frozenset[str] | None,
    ) -> tuple[list[Edge], bool]:
        """The connections among the items, and whether any were left out.

        When there are too many, the ones that lead from the start to each item come
        first, or an item would be drawn with nothing to say why it is there. Without a
        start, one for each item does.
        """
        ids = [item.node.id for item in items]
        edges = await self._repos.edges.between(
            ids, scope=scope, limit=MAX_CONNECTIONS + 1, relationships=relationships
        )
        if len(edges) <= MAX_CONNECTIONS:
            return edges, False
        kept: dict[uuid.UUID, Edge] = {}
        for step in range(1, MAX_STEPS + 1):
            leading = await self._repos.edges.between(
                [item.node.id for item in items if item.steps == step - 1],
                other_ends=[item.node.id for item in items if item.steps == step],
                scope=scope,
                limit=MAX_CONNECTIONS,
                relationships=relationships,
            )
            kept.update((edge.id, edge) for edge in leading)
        if not kept:
            kept = await self._one_each(ids, edges, scope, relationships)
        kept.update((edge.id, edge) for edge in edges)
        return list(kept.values())[:MAX_CONNECTIONS], True

    async def _one_each(
        self,
        ids: list[uuid.UUID],
        edges: list[Edge],
        scope: ContentFilter,
        relationships: frozenset[str] | None,
    ) -> dict[uuid.UUID, Edge]:
        """A connection for every item that has one among the others."""
        kept: dict[uuid.UUID, Edge] = {}
        bare = set(ids)
        while edges and bare:
            for edge in edges:
                if edge.source_id in bare or edge.target_id in bare:
                    kept[edge.id] = edge
                    bare -= {edge.source_id, edge.target_id}
            # Those whose connections were all too far down the list to be read.
            edges = await self._repos.edges.between(
                sorted(bare),
                other_ends=ids,
                scope=scope,
                limit=MAX_CONNECTIONS,
                relationships=relationships,
            )
        return kept

    async def _around(
        self,
        start: uuid.UUID,
        query: MapConnectionsQuery,
        resolved: ResolvedQuery,
        relationships: frozenset[str] | None,
        scope: ContentFilter,
    ) -> tuple[dict[uuid.UUID, int | None], bool]:
        """Each item within the steps, with how many it takes, and whether any more."""
        if await self._repos.nodes.get(start, scope=scope) is None:
            raise NodeNotFoundError(f"Node {start} not found")
        found: dict[uuid.UUID, int | None] = {start: 0}
        edge_of_map = [start]
        for step in range(1, query.steps + 1):
            room = query.limit - len(found)
            near = await self._repos.nodes.neighbours(
                edge_of_map,
                scope=scope,
                resolved=resolved,
                exclude_ids=found.keys(),
                limit=room + 1,
                relationships=relationships,
            )
            edge_of_map = near[:room]
            found.update(dict.fromkeys(edge_of_map, step))
            if len(near) > room:
                return found, True
            if not near:
                break
        return found, False

    async def _matching(
        self, limit: int, resolved: ResolvedQuery, scope: ContentFilter
    ) -> tuple[dict[uuid.UUID, int | None], bool]:
        hits = await self._repos.nodes.search(
            scope=scope, resolved=resolved, after=None, limit=limit + 1
        )
        return {hit.node.id: None for hit in hits[:limit]}, len(hits) > limit

    async def _types(
        self, slugs: frozenset[str] | None, scope: ContentFilter
    ) -> tuple[frozenset[str] | None, list[QueryWarning]]:
        """The types asked for that exist, with subtypes, and those that do not."""
        if not slugs:
            return slugs, []
        types = await load_edge_types(self._repos, scope)
        known = frozenset(
            str(t.slug) for t in types if str(t.slug) in slugs or t.parent in slugs
        )
        return known, [
            QueryWarning(
                path="relationships",
                message=f"The connection type '{slug}' no longer exists.",
            )
            for slug in sorted(slugs - known)
        ]

    async def _items(
        self, steps: Mapping[uuid.UUID, int | None], scope: ContentFilter
    ) -> list[MappedItem]:
        nodes = await self._repos.nodes.list(
            scope=scope, after=None, limit=len(steps), ids=list(steps)
        )
        counts = await self._repos.nodes.connection_counts(list(steps), scope=scope)
        by_id = {node.id: node for node in nodes}
        return [
            MappedItem(
                node=by_id[node_id], steps=step, connections=counts.get(node_id, 0)
            )
            for node_id, step in steps.items()
            if node_id in by_id
        ]

    async def _covers(self, ids: list[uuid.UUID], actor: Actor) -> dict[uuid.UUID, str]:
        if self._item_covers is None or not ids:
            return {}
        covers = await self._item_covers.thumbnails(ids, actor)
        return {node_id: cover.url for node_id, cover in covers.items()}


def _check(query: MapConnectionsQuery) -> None:
    if not 1 <= query.steps <= MAX_STEPS:
        raise InvalidQueryError(f"The steps must be 1 to {MAX_STEPS}.", path="steps")
    if not 1 <= query.limit <= MAX_ITEMS:
        raise InvalidQueryError(f"The limit must be 1 to {MAX_ITEMS}.", path="limit")
