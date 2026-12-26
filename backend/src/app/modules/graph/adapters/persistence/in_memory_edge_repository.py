from collections.abc import Callable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from app.modules.graph.adapters.persistence.query_eval import (
    edge_matches,
    edge_sort_values,
    is_after,
    order_hits,
)
from app.modules.graph.domain.query import EdgeHit
from app.shared_kernel.paging import page_rows, timestamp_value
from app.shared_kernel.text import matches_text

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.query import Cursor, ResolvedQuery
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


type EdgeStore = dict[uuid.UUID, Edge]
type NameOf = Callable[[uuid.UUID], str | None]


def _values(value: Any) -> Iterator[str]:  # noqa: ANN401
    """Every string or number inside `value`, nested ones too; keys never."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, str | int | float):
        yield str(value)
    elif isinstance(value, Mapping):
        for inner in value.values():
            yield from _values(inner)
    elif isinstance(value, list | tuple):
        for inner in value:
            yield from _values(inner)


def has_text(edge: Edge, q: str | None, name_of: NameOf | None) -> bool:
    """Whether the connection's type, details or an end item's name hold `q`."""
    names = name_of or (lambda _id: None)
    return matches_text(
        q,
        edge.type,
        names(edge.source_id),
        names(edge.target_id),
        *_values(edge.attributes),
    )


def _paged(
    edges: builtins.list[Edge],
    page: PageRequest,
    q: str | None,
    name_of: NameOf | None = None,
) -> Page[Edge]:
    """One page of `edges` whose type, details or end items' names contain `q`."""
    return page_rows(
        [edge for edge in edges if has_text(edge, q, name_of)],
        page,
        id_of=lambda edge: edge.id,
        values={
            "type": lambda edge: edge.type.lower(),
            "created_at": lambda edge: timestamp_value(edge.created_at),
            "updated_at": lambda edge: timestamp_value(edge.updated_at),
            "deleted_at": lambda edge: (
                None if edge.deleted_at is None else timestamp_value(edge.deleted_at)
            ),
        },
    )


class InMemoryEdgeRepository:
    """Dict-backed `EdgeRepository` for tests and the in-memory adapter.

    Pass a `store` to share the edges with a reader such as the in-memory node
    repository, which needs them to evaluate connection conditions.
    """

    def __init__(
        self, store: EdgeStore | None = None, name_of: NameOf | None = None
    ) -> None:
        self._edges: EdgeStore = {} if store is None else store
        # How a search for text reads the name of an item at a connection's end.
        self._name_of = name_of

    def _visible(self, scope: ContentFilter) -> builtins.list[Edge]:
        """The one visibility rule: live edges the `scope` covers.

        Edges with no owner are visible only under `everyone()`.
        """
        return [
            edge
            for edge in self._edges.values()
            if not edge.is_deleted and scope.covers(edge.owner_id)
        ]

    async def add(self, edge: Edge) -> None:
        """Add a new edge."""
        self._edges[edge.id] = edge

    async def save(self, edge: Edge) -> None:
        """Persist changes to an existing edge."""
        self._edges[edge.id] = edge

    async def get(self, edge_id: uuid.UUID, *, scope: ContentFilter) -> Edge | None:
        """Return the edge with `edge_id`, or `None` if missing, deleted or unseen."""
        return next((e for e in self._visible(scope) if e.id == edge_id), None)

    async def with_ids(
        self, edge_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> builtins.list[Edge]:
        """Return the edges with those ids, without any missing, deleted or unseen."""
        return [edge for edge in self._visible(scope) if edge.id in edge_ids]

    async def get_deleted(
        self, edge_id: uuid.UUID, *, scope: ContentFilter
    ) -> Edge | None:
        """Return the soft-deleted edge with `edge_id`, or `None` if live or unseen."""
        edge = self._edges.get(edge_id)
        if edge is None or not edge.is_deleted or not scope.covers(edge.owner_id):
            return None
        return edge

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Edge]:
        """List soft-deleted edges in `scope`, one page in the order `page` asks."""
        return _paged(
            [
                edge
                for edge in self._edges.values()
                if edge.is_deleted and scope.covers(edge.owner_id)
            ],
            page,
            q,
        )

    async def list_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> list[Edge]:
        """List non-deleted edge where `node_id` is the source or target."""
        ordered = sorted(
            (
                edge
                for edge in self._visible(scope)
                if edge.source_id == node_id or edge.target_id == node_id
            ),
            key=lambda edge: edge.id,
        )
        if after is not None:
            ordered = [edge for edge in ordered if edge.id > after]
        return ordered[:limit]

    async def between(
        self,
        node_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        limit: int,
        relationships: Collection[str] | None = None,
        other_ends: Collection[uuid.UUID] | None = None,
    ) -> builtins.list[Edge]:
        """Live edges with both ends in `node_ids`, by id, at most `limit`."""
        others = node_ids if other_ends is None else other_ends
        found = [
            edge
            for edge in self._visible(scope)
            if (
                (edge.source_id in node_ids and edge.target_id in others)
                or (edge.target_id in node_ids and edge.source_id in others)
            )
            and (relationships is None or edge.type in relationships)
        ]
        return sorted(found, key=lambda edge: edge.id)[:limit]

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        node_id: uuid.UUID | None = None,
        type_slug: str | None = None,
        source_id: uuid.UUID | None = None,
        target_id: uuid.UUID | None = None,
    ) -> Page[Edge]:
        """List non-deleted edges in `scope`, one page in the order `page` asks."""
        kept = [
            edge
            for edge in self._visible(scope)
            if (node_id is None or node_id in (edge.source_id, edge.target_id))
            and (type_slug is None or edge.type == type_slug)
            and (source_id is None or edge.source_id == source_id)
            and (target_id is None or edge.target_id == target_id)
        ]
        return _paged(kept, page, q, self._name_of)

    async def page_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
    ) -> Page[Edge]:
        """One page of the non-deleted edges where `node_id` is source or target."""
        touching = [
            edge
            for edge in self._visible(scope)
            if edge.source_id == node_id or edge.target_id == node_id
        ]
        return _paged(touching, page, q, self._name_of)

    async def retype(self, old: str, new: str, *, scope: ContentFilter) -> int:
        """Move connections of type `old`, deleted ones included, to type `new`."""
        found = [
            edge
            for edge in self._edges.values()
            if edge.type == old and scope.covers(edge.owner_id)
        ]
        for edge in found:
            edge.type = new
            edge.touch()
        return len(found)

    async def has_edges_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return True if any non-deleted edges reference `type_slug`."""
        return any(edge.type == type_slug for edge in self._visible(scope))

    def _with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> builtins.list[Edge]:
        def matches(edge: Edge) -> bool:
            if edge.type != type_slug or key not in edge.attributes:
                return False
            if sub_key is None:
                held = edge.attributes[key]
                return (
                    value is None
                    or held == value
                    or (isinstance(held, list) and value in held)
                )
            rows = edge.attributes[key]
            return isinstance(rows, list) and any(
                isinstance(row, dict)
                and sub_key in row
                and (value is None or row[sub_key] == value)
                for row in rows
            )

        return sorted(
            (edge for edge in self._visible(scope) if matches(edge)),
            key=lambda edge: edge.id,
        )

    async def count_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> int:
        """Count non-deleted edges of `type_slug` whose attributes contain `key`."""
        return len(
            self._with_attribute(
                type_slug, key, scope=scope, sub_key=sub_key, value=value
            )
        )

    async def list_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        after: uuid.UUID | None,
        limit: int,
    ) -> builtins.list[Edge]:
        """List non-deleted edges of `type_slug` holding `key`, ordered by id."""
        edges = self._with_attribute(type_slug, key, scope=scope, sub_key=sub_key)
        if after is not None:
            edges = [edge for edge in edges if edge.id > after]
        return edges[:limit]

    async def purge(self, edge_id: uuid.UUID) -> None:
        """Hard-delete the edge row, live or soft-deleted; an unknown id is a no-op."""
        self._edges.pop(edge_id, None)

    async def ids_for_node(self, node_id: uuid.UUID) -> builtins.list[uuid.UUID]:
        """The ids of every edge, live or soft-deleted, touching `node_id`."""
        return [
            e.id for e in self._edges.values() if node_id in (e.source_id, e.target_id)
        ]

    async def purge_for_node(self, node_id: uuid.UUID) -> None:
        """Hard-delete every edge, live or soft-deleted, touching `node_id`."""
        for edge_id in [
            e.id for e in self._edges.values() if node_id in (e.source_id, e.target_id)
        ]:
            del self._edges[edge_id]

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Edge]:
        """List connections soft-deleted before `cutoff`, oldest first (ties by id)."""
        return self._before(cutoff)[:limit]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many connections were soft-deleted before `cutoff`, any owner."""
        return len(self._before(cutoff))

    def _before(self, cutoff: datetime) -> builtins.list[Edge]:
        """Rows soft-deleted before `cutoff`, oldest first (ties by id)."""
        return sorted(
            (
                row
                for row in self._edges.values()
                if row.deleted_at is not None and row.deleted_at < cutoff
            ),
            key=lambda row: (row.deleted_at, row.id),
        )

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any connection in `scope`, live or deleted, has the type."""
        return any(
            edge.type == type_slug and scope.covers(edge.owner_id)
            for edge in self._edges.values()
        )

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every connection with no owner or a legacy owner."""
        claimed = [
            row
            for row in self._edges.values()
            if row.owner_id is None or row.owner_id in legacy_owner_ids
        ]
        for row in claimed:
            row.owner_id = owner_id
        return len(claimed)

    def _matching(
        self,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        node_id: uuid.UUID | None = None,
    ) -> builtins.list[EdgeHit]:
        """Every matching edge in the query's order (nulls last, then id)."""
        where = resolved.query.where
        hits = [
            EdgeHit(edge=edge, sort_values=edge_sort_values(edge, resolved))
            for edge in sorted(self._visible(scope), key=lambda edge: edge.id)
            if node_id is None or node_id in (edge.source_id, edge.target_id)
            if where is None
            or edge_matches(
                edge, where, resolved, lambda e, q: has_text(e, q, self._name_of)
            )
        ]
        return order_hits(hits, resolved.query.sort)

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        node_id: uuid.UUID | None = None,
    ) -> builtins.list[EdgeHit]:
        """Return live edges matching the query, in its order, one page."""
        hits = self._matching(scope, resolved, node_id)
        if after is not None:
            hits = [h for h in hits if is_after(h, after, resolved.query.sort)]
        return hits[:limit]

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        node_id: uuid.UUID | None = None,
    ) -> int:
        """Return how many live edges in `scope` match the query, up to `limit`."""
        count = len(self._matching(scope, resolved, node_id))
        return count if limit is None else min(count, limit)
