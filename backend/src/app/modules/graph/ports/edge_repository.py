from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.query import Cursor, EdgeHit, ResolvedQuery
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class EdgeRepository(Protocol):
    """Access to edge, independent of storage backend."""

    async def add(self, edge: Edge) -> None:
        """Add a new edge."""
        ...

    async def save(self, edge: Edge) -> None:
        """Persist changes to an existing edge."""
        ...

    async def get(self, edge_id: uuid.UUID, *, scope: ContentFilter) -> Edge | None:
        """Return the edge with `edge_id`, or `None` if missing, deleted or unseen."""
        ...

    async def with_ids(
        self, edge_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> builtins.list[Edge]:
        """Return the edges with those ids, without any missing, deleted or unseen."""
        ...

    async def get_deleted(
        self, edge_id: uuid.UUID, *, scope: ContentFilter
    ) -> Edge | None:
        """Return the soft-deleted edge with `edge_id`, or `None` if live or unseen."""
        ...

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Edge]:
        """List soft-deleted edges in `scope`, one page in the order `page` asks.

        The sort key is `deleted_at`; with none, the order is by id.
        """
        ...

    async def list_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> list[Edge]:
        """List non-deleted edge where `node_id` is the source or target."""
        ...

    async def between(
        self,
        node_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        limit: int,
        relationships: Collection[str] | None = None,
        other_ends: Collection[uuid.UUID] | None = None,
    ) -> builtins.list[Edge]:
        """Live edges with both ends in `node_ids`, by id, at most `limit`.

        `relationships` keeps edges of those types: `None` keeps all. With
        `other_ends`, one end is in `node_ids` and the other in those.
        """
        ...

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
        """List non-deleted edges in `scope`, one page in the order `page` asks.

        `q` keeps the connections whose type, own details or the name of an item at
        either end contains it, ignoring case and accents.

        Each of `node_id`, `type_slug`, `source_id` and `target_id` that is given keeps
        only the connections at either end of that item, of that type, from that item,
        or to that item.

        The sort keys are `type` (ignoring case), `created_at` and `updated_at`;
        with none, the order is by id.

        Raises:
            InvalidCursorError: `page.after` is from a different sort or order.
        """
        ...

    async def page_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
    ) -> Page[Edge]:
        """One page of the non-deleted edges where `node_id` is source or target.

        Sorted and resumed as `list` is.
        """
        ...

    async def retype(self, old: str, new: str, *, scope: ContentFilter) -> int:
        """Give every connection in `scope` of type `old` the type `new`.

        Deleted ones included, so a restored connection keeps its type. Returns the
        count.
        """
        ...

    async def has_edges_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return True if any non-deleted edges reference `type_slug`."""
        ...

    async def count_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> int:
        """Count non-deleted edges of `type_slug` whose attributes contain `key`.

        With `value`, only those where the attribute equals that string. With
        `sub_key`, `key` names a group (array-of-objects) property and this
        counts edges where any row of that array holds `sub_key` (optionally
        equal to `value`), rather than `key` itself.
        """
        ...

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
        """List non-deleted edges of `type_slug` holding `key`, ordered by id.

        With `sub_key`, `key` names a group property and this lists edges
        where any row of that array holds `sub_key`.
        """
        ...

    async def purge(self, edge_id: uuid.UUID) -> None:
        """Hard-delete the edge row, live or soft-deleted; an unknown id is a no-op."""
        ...

    async def ids_for_node(self, node_id: uuid.UUID) -> builtins.list[uuid.UUID]:
        """The ids of every edge, live or soft-deleted, touching `node_id`."""
        ...

    async def purge_for_node(self, node_id: uuid.UUID) -> None:
        """Hard-delete every edge, live or soft-deleted, touching `node_id`."""
        ...

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Edge]:
        """List connections soft-deleted before `cutoff`, oldest first (ties by id).

        System-level and unscoped: every owner, for the retention purge.
        """
        ...

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many connections were soft-deleted before `cutoff`, any owner."""
        ...

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any connection in `scope`, live or deleted, has `type_slug`.

        For the retention purge of relationship types, scoped to the type's owner.
        """
        ...

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every connection with no owner or a legacy owner.

        System-level and unscoped, deleted rows included. Returns the count.
        """
        ...

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        node_id: uuid.UUID | None = None,
    ) -> builtins.list[EdgeHit]:
        """Return live edges matching the query, in its order, one page.

        As `NodeRepository.search`, with the query's field conditions read on the
        connection's own details: a field counts only on connections of the type it
        names or a subtype. Order is the query's sort keys (nulls last) then id.
        With `node_id`, only connections to or from that item count.
        """
        ...

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        node_id: uuid.UUID | None = None,
    ) -> int:
        """Return how many live edges in `scope` match the query, up to `limit`."""
        ...
