from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import collections.abc
    import uuid
    from collections.abc import Collection, Mapping, Sequence
    from datetime import datetime

    from app.modules.graph.domain.aggregate import (
        GroupValue,
        MeasureValue,
        ResolvedGroup,
        ResolvedMeasure,
    )
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.expression_functions import Value
    from app.modules.graph.domain.location import Box, PointField, PointGroup
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.query import (
        Cursor,
        ItemFieldUse,
        RelationshipInfo,
        ResolvedQuery,
        SearchHit,
        TypeCount,
    )
    from app.modules.graph.domain.reach import ReachDirection, Reached
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class NodeRepository(Protocol):
    """Access to node, independent of storage backend.

    Every method that returns or counts content takes a required `scope`: only
    nodes the scope covers are visible (ownerless nodes only to `everyone()`).
    """

    async def add(self, node: Node) -> None:
        """Add a new node.

        A node whose `favourite` is set is added as its owner's favourite.
        """
        ...

    async def save(self, node: Node) -> None:
        """Persist changes to an existing node."""
        ...

    async def mark_edited(
        self, node_id: uuid.UUID, at: datetime, *, scope: ContentFilter
    ) -> None:
        """Note when the owner last worked on an item, changing nothing else."""
        ...

    async def get(self, node_id: uuid.UUID, *, scope: ContentFilter) -> Node | None:
        """Return the node with `node_id`, or `None` if missing, deleted or unseen.

        `Node.favourite` is the favourite of the person `scope` names; under
        `everyone()` it is always `False`. Every read that returns nodes does this.
        """
        ...

    async def set_favourite(
        self, node_id: uuid.UUID, favourite: bool, *, scope: ContentFilter
    ) -> None:
        """Favourite or unfavourite a live node for the person `scope` names.

        Only that person's favourite changes; the node is untouched. An id the
        scope cannot see does nothing. Raises `ValueError` under `everyone()`,
        which names no one.
        """
        ...

    async def list(
        self,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
    ) -> list[Node]:
        """List non-deleted node ordered by id, starting after `after` if given.

        `q` matches the name, the description and any string or number value in
        the attributes (never key names, booleans or nulls). For a node whose
        type is a key of `attribute_search_exclusions`, the listed top-level
        attribute keys are not searched. `ids` restricts results to those nodes:
        `None` applies no restriction, an empty collection matches nothing.
        """
        ...

    async def page(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
    ) -> Page[Node]:
        """One page of non-deleted nodes, in the order `page` asks.

        Filters as `list`. The sort keys are `name` (ignoring case and accents),
        `type`, `created_at` and `updated_at`; with none, the order is by id.

        Raises:
            InvalidCursorError: `page.after` is from a different sort or order.
        """
        ...

    async def count(
        self,
        *,
        scope: ContentFilter,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
        limit: int | None = None,
    ) -> int:
        """Return the number of non-deleted nodes matching the given filters.

        With `limit`, counting stops at that many matches.
        """
        ...

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> builtins.list[SearchHit]:
        """Return live nodes matching the query, in its order, one page.

        Order is the query's sort keys (nulls last) then id. `after` keeps only
        rows strictly later in that order. A field condition whose key is not in
        `resolved.field_kinds` matches nothing. Stored values of the wrong JSON
        type never match and never raise. Nodes in `exclude_ids` are left out
        before the page is cut, so they never use up its `limit`.
        """
        ...

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> int:
        """Return how many live nodes in `scope` match the query.

        With `limit`, the result never exceeds it and the database stops
        counting once it has found that many. With `ids`, only those nodes count;
        nodes in `exclude_ids` never do.
        """
        ...

    async def map_points(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        area: Box,
        cell: float,
        field: PointField | None = None,
    ) -> builtins.list[PointGroup]:
        """Return the places of matching items inside `area`, grouped by square.

        A place is any location value, or only those of `field`. Grouping is as
        `domain.location.group_points`, with squares `cell` degrees on a side.
        """
        ...

    async def count_unplaced(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        field: PointField | None = None,
        limit: int,
    ) -> int:
        """Return how many matching items have no place (in `field`), up to `limit`."""
        ...

    async def aggregate(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the live nodes in `scope` that match the query.

        One value per measure, in order. An item whose field is empty, or not of the
        kind the measure reads, is left out of that measure, so `avg` is over the
        items that have a value. With no value to read the answer is `None` (a count
        is 0), and a money measure has no currencies. A money measure gives one value
        per currency, sorted by currency code, and never mixes them.
        """
        ...

    async def related_values(
        self,
        nodes: Sequence[Node],
        steps: Collection[Related],
        *,
        scope: ContentFilter,
        relationships: Mapping[str, RelationshipInfo],
        wheres: Mapping[Related, ResolvedQuery] | None = None,
    ) -> builtins.dict[uuid.UUID, builtins.dict[Related, Value | None]]:
        """What each related step gives for each of `nodes`, by node id, in one go.

        A connection counts once when it is of the step's relationship (or a subtype)
        in its direction and its far item is live, in `scope` and, when the step has a
        `where`, one that `wheres` holds the resolved form of. A step whose `where` is
        not in `wheres` could not be resolved and is missing.
        """
        ...

    async def aggregate_connections(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the connections touching the items that match.

        A live connection counts once when at least one end is a matching item and
        both ends are live items in `scope`. A measure reads a field of the
        connection (its type's, with its subtypes); the rules for a value and for
        money are those of `aggregate`.
        """
        ...

    async def aggregate_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[GroupValue]:
        """Evaluate the measures in each group of the live nodes that match the query.

        Every group is returned, in no particular order, each with its item count and
        one value per measure as `aggregate` gives it. A node with no value for the
        grouping is in the group whose key is `None`; a node in several groups (a
        tag, a multiple-choice value) is counted in each.
        """
        ...

    async def aggregate_outside_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
        shown: collections.abc.Collection[str | None],
    ) -> GroupValue:
        """Evaluate the measures over the matching nodes in a group not in `shown`.

        A node counts once, however many hidden groups it is in. The result's key is
        `None`.
        """
        ...

    async def item_fields(
        self, *, scope: ContentFilter, limit: int, type_slug: str | None = None
    ) -> builtins.list[ItemFieldUse]:
        """List the per-item fields declared in the overlays of live nodes in `scope`.

        With `type_slug`, only nodes of that item type count.

        Only properties with an explicit, filterable `x-menagerist.kind` that are
        not archived count. Rows group by (key, kind); `label` is the most common
        non-empty `title` in the group (ties by title), else the key. Ordered by
        count descending then key then kind; at most `limit` rows.
        """
        ...

    async def random(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery | None = None,
        type: str | collections.abc.Collection[str] | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> Node | None:
        """Return one live node in `scope` chosen at random, or `None` if none match.

        `resolved` narrows by a query (a smart collection), `type`, `favourite`
        (the scope's person's own) and `ids` as `list` does; an empty `ids`
        matches nothing.
        """
        ...

    async def reach(
        self,
        start_id: uuid.UUID,
        *,
        relationship: str,
        direction: ReachDirection,
        max_depth: int,
        scope: ContentFilter,
    ) -> builtins.list[Reached]:
        """Items reachable from `start_id` by `relationship` within `max_depth` hops.

        `out` follows connections where the current item is the source, `in`
        where it is the target. Only live connections and live items in `scope`
        are walked, so a deleted or unseen item ends that branch. Each item is
        reported once, at its shallowest depth; `start_id` itself never is.
        Ordered by depth, then id.
        """
        ...

    async def neighbours(
        self,
        of: collections.abc.Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        exclude_ids: collections.abc.Collection[uuid.UUID],
        limit: int,
        relationships: collections.abc.Collection[str] | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Ids of live items one connection from any of `of`, either way round.

        Only those the query matches, without `exclude_ids`, each once and in id
        order. `relationships` keeps connections of those types: `None` keeps all, an
        empty collection none. The query's sort is ignored.
        """
        ...

    async def connection_counts(
        self,
        node_ids: collections.abc.Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> dict[uuid.UUID, int]:
        """How many live connections to live items each item has; none is left out."""
        ...

    async def most_connected(
        self,
        *,
        scope: ContentFilter,
        limit: int,
        relationships: collections.abc.Collection[str] | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Ids of live items, the most connected first (ties by id), up to `limit`.

        Items with no connections come last. `relationships` counts connections of
        those types only; `None` counts all.
        """
        ...

    async def count_by_type(
        self,
        *,
        scope: ContentFilter,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        resolved: ResolvedQuery | None = None,
    ) -> builtins.list[TypeCount]:
        """Count the live nodes in `scope` per item type, one row per type in use.

        Untyped nodes are one row with `type` `None`. Rows are ordered by count
        descending, then type ascending with the untyped row last. `ids` keeps
        only those nodes (an empty collection matches nothing) and `resolved`
        only the nodes a query matches, as `list` and `search` do.
        """
        ...

    async def clear_type(self, type_slug: str, *, scope: ContentFilter) -> None:
        """Null out `type` on all non-deleted nodes that reference `type_slug`."""
        ...

    async def types_of(
        self, node_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, str]:
        """Return the type slug of each of these non-deleted nodes that has one."""
        ...

    async def ids_with_attribute_value(
        self,
        type_slug: str,
        key: str,
        value: str | int | float,
        *,
        scope: ContentFilter,
        limit: int,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` whose `key` equals `value`.

        Only an attribute equal to `value` and of its kind matches: text finds text
        and a number a number, never a yes/no or a list holding it.
        Ordered by id, at most `limit`.
        """
        ...

    async def namesakes(
        self,
        type_slug: str,
        names: Sequence[str],
        *,
        scope: ContentFilter,
    ) -> dict[str, tuple[uuid.UUID, str]]:
        """For each of `names`, one live node of `type_slug` called that: id and name.

        Case and accents are ignored. Of several, the one with the lowest id; a name
        none has is left out. The keys are the names as given.
        """
        ...

    async def ids_with_name(
        self,
        type_slug: str,
        name: str,
        *,
        scope: ContentFilter,
        limit: int,
        ignore_case: bool = False,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` named exactly `name`.

        Case-sensitive unless `ignore_case`, which lowercases both sides. Ordered by
        id, at most `limit`.
        """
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
        """Count non-deleted nodes of `type_slug` whose attributes contain `key`.

        With `value`, only those where the attribute equals that string. With
        `sub_key`, `key` names a group (array-of-objects) property and this
        counts nodes where any row of that array holds `sub_key` (optionally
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
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` holding `key`, ordered by id.

        With `sub_key`, `key` names a group property and this lists nodes
        where any row of that array holds `sub_key`.
        """
        ...

    async def list_with_item_field(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` whose own overlay defines `key`.

        Ordered by id, at most `limit`, after `after` when given.
        """
        ...

    async def list_attribute_values(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        q: str | None = None,
        limit: int = 20,
    ) -> builtins.list[tuple[str, int]]:
        """Distinct string values of `key` on non-deleted nodes of `type_slug`.

        Returned with counts. Only string-typed values are considered
        (numbers/booleans/nulls/objects/arrays are ignored). Case-sensitive
        value grouping (exact string match), but `q` if given filters
        case-insensitively by substring. Ordered by count descending, then
        value ascending. At most `limit` rows.
        """
        ...

    async def get_deleted(
        self, node_id: uuid.UUID, *, scope: ContentFilter
    ) -> Node | None:
        """Return the soft-deleted node with `node_id`, or `None` if live or unseen."""
        ...

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Node]:
        """List soft-deleted nodes in `scope`, one page in the order `page` asks.

        The sort keys are `deleted_at` and `name` (ignoring case); with none, the
        order is by id. The deleted list asks for `deleted_at`, newest first.
        """
        ...

    async def count_deleted(self, *, scope: ContentFilter) -> int:
        """Return the number of soft-deleted nodes in `scope`."""
        ...

    async def purge(self, node_id: uuid.UUID) -> None:
        """Hard-delete the node row, live or soft-deleted; an unknown id is a no-op.

        The caller purges the node's connections first (`EdgeRepository`).
        """
        ...

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Node]:
        """List items soft-deleted before `cutoff`, oldest first (ties by id).

        System-level and unscoped: every owner, for the retention purge.
        """
        ...

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many items were soft-deleted before `cutoff`, any owner."""
        ...

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any item in `scope`, live or soft-deleted, has `type_slug`.

        For the retention purge of item types, scoped to the type's owner.
        """
        ...

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every node with no owner or a legacy owner.

        System-level and unscoped, deleted rows included. Returns the count.
        """
        ...
