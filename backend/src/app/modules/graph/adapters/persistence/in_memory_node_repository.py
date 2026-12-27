import random
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.aggregate_eval import (
    group_values,
    measure_values,
    outside_group_values,
    with_computed,
)
from app.modules.graph.adapters.persistence.query_env import QueryEnv
from app.modules.graph.adapters.persistence.query_eval import (
    is_after,
    matches,
    order_hits,
    related_matchers,
    sort_values,
)
from app.modules.graph.adapters.persistence.related_eval import related_values
from app.modules.graph.adapters.persistence.text_match import fold, text_matches
from app.modules.graph.adapters.persistence.type_slugs import slugs as _slugs
from app.modules.graph.application.field_kinds import KIND_OPERATORS
from app.modules.graph.application.schema_meta import NAMESPACE
from app.modules.graph.domain import reach as reach_rules
from app.modules.graph.domain.location import PlacePoint, group_points, points_of
from app.modules.graph.domain.query import ItemFieldUse, SearchHit, TypeCount
from app.modules.graph.domain.reach import Reached
from app.shared_kernel.paging import Page, page_rows, timestamp_value
from app.shared_kernel.text import matches_text

if TYPE_CHECKING:
    import builtins
    import collections.abc
    import uuid
    from collections.abc import Collection, Mapping, Sequence

    from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
        EdgeStore,
    )
    from app.modules.graph.domain.aggregate import (
        GroupValue,
        MeasureValue,
        ResolvedGroup,
        ResolvedMeasure,
    )
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.expression_functions import Value
    from app.modules.graph.domain.location import Box, PointField, PointGroup
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.query import Cursor, RelationshipInfo, ResolvedQuery
    from app.modules.graph.domain.reach import ReachDirection
    from app.modules.graph.ports.external_conditions import ExternalConditions
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest


def _label(key: str, titles: Mapping[str, int]) -> str:
    """The most common non-empty title (ties by title), else `key`."""
    named = sorted((-n, title) for title, n in titles.items() if title)
    return named[0][1] if named else key


def _same_value(stored: object, value: str | int | float) -> bool:
    """Whether `stored` is `value` and of its kind, as JSON containment compares."""
    if isinstance(stored, bool) or isinstance(stored, str) != isinstance(value, str):
        return False
    return isinstance(stored, str | int | float) and stored == value


class InMemoryNodeRepository:
    """Dict-backed `NodeRepository` for tests and the in-memory adapter."""

    def __init__(
        self,
        external: ExternalConditions | None = None,
        edges: EdgeStore | None = None,
    ) -> None:
        self._nodes: dict[uuid.UUID, Node] = {}
        self._external = external
        self._edges: EdgeStore = {} if edges is None else edges
        # (user, item) -> when it was favourited; the twin of `node_favourites`.
        self._favourites: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}

    def connected(
        self, node_id: uuid.UUID, scope: ContentFilter
    ) -> builtins.list[tuple[Edge, Node]]:
        """Live connections in `scope` touching the item, each with its far item.

        Reads the edge store shared with `InMemoryEdgeRepository`; the far item
        must be live and in `scope`.
        """
        pairs: builtins.list[tuple[Edge, Node]] = []
        for edge in self._edges.values():
            if edge.is_deleted or not scope.covers(edge.owner_id):
                continue
            if node_id not in (edge.source_id, edge.target_id):
                continue
            far_id = edge.target_id if edge.source_id == node_id else edge.source_id
            far = self._nodes.get(far_id)
            if far is not None and not far.is_deleted and scope.covers(far.owner_id):
                pairs.append((edge, far))
        return pairs

    def _neighbours(
        self, scope: ContentFilter
    ) -> collections.abc.Callable[[Node], builtins.list[tuple[Edge, Node]]]:
        return lambda node: self.connected(node.id, scope)

    def reached(
        self,
        node_id: uuid.UUID,
        *,
        relationship: str | tuple[str, ...],
        direction: ReachDirection,
        max_depth: int,
        scope: ContentFilter,
    ) -> builtins.list[Node]:
        """The items `reach` finds from `node_id`, for the in-memory evaluator."""
        return [
            self._nodes[found.node_id]
            for found in self._walk(
                node_id,
                relationship=relationship,
                direction=direction,
                max_depth=max_depth,
                scope=scope,
            )
        ]

    async def reach(
        self,
        start_id: uuid.UUID,
        *,
        relationship: str,
        direction: ReachDirection,
        max_depth: int,
        scope: ContentFilter,
    ) -> builtins.list[Reached]:
        """Items reachable from `start_id` by `relationship`, breadth-first."""
        return self._walk(
            start_id,
            relationship=relationship,
            direction=direction,
            max_depth=max_depth,
            scope=scope,
        )

    def _walk(
        self,
        start_id: uuid.UUID,
        *,
        relationship: str | tuple[str, ...],
        direction: ReachDirection,
        max_depth: int,
        scope: ContentFilter,
    ) -> builtins.list[Reached]:
        """The twin of the Postgres walk.

        A visited set stops loops, so each item is reported once at its
        shallowest depth.
        """
        slugs = (relationship,) if isinstance(relationship, str) else relationship
        seen = {start_id}
        frontier = [start_id]
        found: builtins.list[Reached] = []
        for depth in range(1, max_depth + 1):
            reached: builtins.list[uuid.UUID] = []
            for edge in self._edges.values():
                if (
                    edge.is_deleted
                    or edge.type not in slugs
                    or not scope.covers(edge.owner_id)
                ):
                    continue
                near, far = (
                    (edge.source_id, edge.target_id)
                    if direction == "out"
                    else (edge.target_id, edge.source_id)
                )
                item = self._nodes.get(far)
                if (
                    near in frontier
                    and far not in seen
                    and item is not None
                    and not item.is_deleted
                    and scope.covers(item.owner_id)
                ):
                    seen.add(far)
                    reached.append(far)
            found.extend(Reached(node_id=n, depth=depth) for n in sorted(reached))
            frontier = reached
            if not frontier:
                break
        if len(found) > reach_rules.MAX_REACHED:
            raise reach_rules.ReachTooLargeError
        return found

    def _visible(self, scope: ContentFilter) -> builtins.list[Node]:
        """The one visibility rule: live nodes the `scope` covers.

        Nodes with no owner are visible only under `everyone()`.
        """
        return [
            node
            for node in self._nodes.values()
            if not node.is_deleted and scope.covers(node.owner_id)
        ]

    def _is_favourite(self, node: Node, scope: ContentFilter) -> bool:
        """Whether the person `scope` stands for has favourited the item."""
        return (
            scope.user_id is not None and (scope.user_id, node.id) in self._favourites
        )

    def _viewed(self, node: Node, scope: ContentFilter) -> Node:
        """Mark the stored item with the viewer's own favourite flag and return it.

        The flag is set on the shared instance (so identity is kept for callers
        that hold it) just before each read returns, which is enough for a test
        double where one read is used at a time.
        """
        node.favourite = self._is_favourite(node, scope)
        return node

    async def add(self, node: Node) -> None:
        """Add a new node, as its owner's favourite if it was created as one."""
        self._nodes[node.id] = node
        if node.favourite and node.owner_id is not None:
            self._favourites[(node.owner_id, node.id)] = datetime.now(UTC)

    async def save(self, node: Node) -> None:
        """Persist changes to an existing node."""
        self._nodes[node.id] = node

    async def mark_edited(
        self, node_id: uuid.UUID, at: datetime, *, scope: ContentFilter
    ) -> None:
        """Note when the owner last worked on an item."""
        node = self._nodes.get(node_id)
        if node is not None and scope.covers(node.owner_id):
            node.edited_at = at

    def name_of(self, node_id: uuid.UUID) -> str | None:
        """The name of item `node_id`, or None, for the edge repository's search."""
        node = self._nodes.get(node_id)
        return None if node is None else node.name

    async def get(self, node_id: uuid.UUID, *, scope: ContentFilter) -> Node | None:
        """Return the node with `node_id`, or `None` if missing, deleted or unseen."""
        found = next((n for n in self._visible(scope) if n.id == node_id), None)
        return None if found is None else self._viewed(found, scope)

    async def set_favourite(
        self, node_id: uuid.UUID, favourite: bool, *, scope: ContentFilter
    ) -> None:
        """Record or remove the scope's person's favourite on a live item."""
        if scope.user_id is None:
            msg = "A favourite belongs to one person; the scope names none."
            raise ValueError(msg)
        if not any(n.id == node_id for n in self._visible(scope)):
            return
        key = (scope.user_id, node_id)
        if not favourite:
            self._favourites.pop(key, None)
        elif key not in self._favourites:
            self._favourites[key] = datetime.now(UTC)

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
        """List non-deleted node ordered by id, starting after `after` if given."""
        ordered = sorted(
            self._visible(scope),
            key=lambda node: node.id,
        )
        if ids is not None:
            ordered = [node for node in ordered if node.id in ids]
        if type is not None:
            ordered = [node for node in ordered if node.type in _slugs(type)]
        if after is not None:
            ordered = [node for node in ordered if node.id > after]
        if q is not None:
            needle = fold(q)
            ordered = [
                node
                for node in ordered
                if text_matches(node, needle, attribute_search_exclusions)
            ]
        if favourite is not None:
            ordered = [
                node for node in ordered if self._is_favourite(node, scope) == favourite
            ]
        return [self._viewed(node, scope) for node in ordered[:limit]]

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
        """One page of non-deleted nodes, in the order `page` asks."""
        found = [
            node
            for node in self._visible(scope)
            if (ids is None or node.id in ids)
            and (type is None or node.type in _slugs(type))
            and (q is None or text_matches(node, fold(q), attribute_search_exclusions))
            and (favourite is None or self._is_favourite(node, scope) == favourite)
        ]
        paged = page_rows(
            found,
            page,
            id_of=lambda node: node.id,
            values={
                "name": lambda node: fold(node.name),
                "type": lambda node: None if node.type is None else node.type.lower(),
                "created_at": lambda node: timestamp_value(node.created_at),
                "updated_at": lambda node: timestamp_value(node.updated_at),
                "edited_at": lambda node: (
                    None if node.edited_at is None else timestamp_value(node.edited_at)
                ),
            },
        )
        return Page(
            items=[self._viewed(node, scope) for node in paged.items], next=paged.next
        )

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
        """Return how many non-deleted nodes match the filters, up to `limit`."""
        nodes = self._visible(scope)
        if ids is not None:
            nodes = [n for n in nodes if n.id in ids]
        if type is not None:
            nodes = [n for n in nodes if n.type in _slugs(type)]
        if q is not None:
            needle = fold(q)
            nodes = [
                n for n in nodes if text_matches(n, needle, attribute_search_exclusions)
            ]
        if favourite is not None:
            nodes = [n for n in nodes if self._is_favourite(n, scope) == favourite]
        return len(nodes) if limit is None else min(len(nodes), limit)

    def _matching(
        self, scope: ContentFilter, resolved: ResolvedQuery
    ) -> builtins.list[SearchHit]:
        """Every matching node in the query's order (nulls last, then id)."""
        where = resolved.query.where
        env = QueryEnv(scope=scope, external=self._external, links=self)
        hits = [
            SearchHit(node=node, sort_values=sort_values(node, resolved, env))
            for node in (
                self._viewed(n, scope)
                for n in sorted(self._visible(scope), key=lambda n: n.id)
            )
            if where is None or matches(node, where, resolved, env)
        ]
        return order_hits(hits, resolved.query.sort)

    def matching_ids(
        self, scope: ContentFilter, resolved: ResolvedQuery
    ) -> set[uuid.UUID]:
        """The ids of the live items the query matches."""
        return {hit.node.id for hit in self._matching(scope, resolved)}

    def live(self, ids: set[uuid.UUID], scope: ContentFilter) -> builtins.list[Node]:
        """Those of `ids` that are live and in `scope`."""
        return [node for node in self._visible(scope) if node.id in ids]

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
        """Ids of live items one connection from any of `of`, in id order."""
        near = {
            item.id
            for node_id in of
            for edge, item in self.connected(node_id, scope)
            if relationships is None or edge.type in relationships
        }
        matching = (hit.node.id for hit in self._matching(scope, resolved))
        found = (i for i in matching if i in near and i not in exclude_ids)
        return sorted(found)[:limit]

    async def connection_counts(
        self,
        node_ids: collections.abc.Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> dict[uuid.UUID, int]:
        """How many live connections to live items each item has."""
        counts = {i: len(self.connected(i, scope)) for i in node_ids}
        return {i: count for i, count in counts.items() if count}

    async def most_connected(
        self,
        *,
        scope: ContentFilter,
        limit: int,
        relationships: collections.abc.Collection[str] | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Ids of live items, the most connected first (ties by id), up to `limit`."""

        def found(node_id: uuid.UUID) -> int:
            return sum(
                relationships is None or edge.type in relationships
                for edge, _ in self.connected(node_id, scope)
            )

        live = [
            node.id
            for node in self._nodes.values()
            if not node.is_deleted and scope.covers(node.owner_id)
        ]
        return sorted(live, key=lambda i: (-found(i), i))[:limit]

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> builtins.list[SearchHit]:
        """Return live nodes matching the query, in its order, one page."""
        hits = self._matching(scope, resolved)
        if exclude_ids:
            hits = [h for h in hits if h.node.id not in exclude_ids]
        if after is not None:
            hits = [h for h in hits if is_after(h, after, resolved.query.sort)]
        return hits[:limit]

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> int:
        """Return how many live nodes in `scope` match the query, up to `limit`."""
        hits = self._matching(scope, resolved)
        if ids is not None:
            hits = [h for h in hits if h.node.id in ids]
        if exclude_ids:
            hits = [h for h in hits if h.node.id not in exclude_ids]
        count = len(hits)
        return count if limit is None else min(count, limit)

    async def map_points(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        area: Box,
        cell: float,
        field: PointField | None = None,
    ) -> builtins.list[PointGroup]:
        """Return the places of matching items inside `area`, grouped by square."""
        return group_points(
            (
                (hit.node.id, point.lat, point.lon)
                for hit in self._matching(scope, resolved)
                for point in _places(hit.node, field)
            ),
            area,
            cell,
        )

    async def count_unplaced(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        field: PointField | None = None,
        limit: int,
    ) -> int:
        """Return how many matching items have no place, up to `limit`."""
        hits = self._matching(scope, resolved)
        return min(sum(1 for h in hits if not _places(h.node, field)), limit)

    async def aggregate(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the live nodes in `scope` that match."""
        hits = self._matching(scope, resolved)
        return measure_values(
            with_computed(
                (hit.node for hit in hits), measures, resolved.today, self, scope
            ),
            measures,
        )

    async def related_values(
        self,
        nodes: collections.abc.Sequence[Node],
        steps: collections.abc.Collection[Related],
        *,
        scope: ContentFilter,
        relationships: collections.abc.Mapping[str, RelationshipInfo],
        wheres: collections.abc.Mapping[Related, ResolvedQuery] | None = None,
    ) -> builtins.dict[uuid.UUID, builtins.dict[Related, Value | None]]:
        """What each related step gives for each of `nodes`, from their connections."""
        filters = related_matchers(wheres or {}, QueryEnv(scope=scope, links=self))
        return {
            node.id: related_values(
                node,
                steps,
                relationships=relationships,
                connected=self.connected(node.id, scope),
                filters=filters,
            )
            for node in nodes
        }

    async def aggregate_connections(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the connections touching the matching nodes."""
        edges: dict[uuid.UUID, Edge] = {}
        for hit in self._matching(scope, resolved):
            for edge, _far in self.connected(hit.node.id, scope):
                edges[edge.id] = edge
        return measure_values(edges.values(), measures)

    async def aggregate_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[GroupValue]:
        """Evaluate the measures in each group of the live nodes in `scope`."""
        hits = self._matching(scope, resolved)
        return group_values(
            with_computed(
                (hit.node for hit in hits), measures, resolved.today, self, scope
            ),
            group,
            measures,
            self._neighbours(scope),
            lambda node: [edge for edge, _far in self.connected(node.id, scope)],
        )

    async def aggregate_outside_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
        shown: collections.abc.Collection[str | None],
    ) -> GroupValue:
        """Evaluate the measures over the nodes in a group that is not `shown`."""
        hits = self._matching(scope, resolved)
        return outside_group_values(
            with_computed(
                (hit.node for hit in hits), measures, resolved.today, self, scope
            ),
            group,
            measures,
            shown,
            self._neighbours(scope),
            lambda node: [edge for edge, _far in self.connected(node.id, scope)],
        )

    async def random(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery | None = None,
        type: str | collections.abc.Collection[str] | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> Node | None:
        """Return one matching live node at random, or `None`."""
        if resolved is None:
            nodes = [self._viewed(n, scope) for n in self._visible(scope)]
        else:
            nodes = [hit.node for hit in self._matching(scope, resolved)]
        if ids is not None:
            nodes = [n for n in nodes if n.id in ids]
        if type is not None:
            nodes = [n for n in nodes if n.type in _slugs(type)]
        if favourite is not None:
            nodes = [n for n in nodes if n.favourite == favourite]
        # Not security-sensitive: this only picks an item to show.
        return random.choice(nodes) if nodes else None

    async def clear_type(self, type_slug: str, *, scope: ContentFilter) -> None:
        """Set `type` to None on all non-deleted nodes if type matches `type_slug`."""
        for node in self._visible(scope):
            if node.type == type_slug:
                node.type = None

    async def types_of(
        self, node_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, str]:
        """Return the type slug of each of these non-deleted nodes that has one."""
        wanted = set(node_ids)
        return {
            node.id: node.type
            for node in self._visible(scope)
            if node.id in wanted and node.type is not None
        }

    def _with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> builtins.list[Node]:
        def matches(node: Node) -> bool:
            if node.type != type_slug or key not in node.attributes:
                return False
            if sub_key is None:
                held = node.attributes[key]
                return (
                    value is None
                    or held == value
                    or (isinstance(held, list) and value in held)
                )
            rows = node.attributes[key]
            return isinstance(rows, list) and any(
                isinstance(row, dict)
                and sub_key in row
                and (value is None or row[sub_key] == value)
                for row in rows
            )

        return sorted(
            (node for node in self._visible(scope) if matches(node)),
            key=lambda node: node.id,
        )

    async def ids_with_attribute_value(
        self,
        type_slug: str,
        key: str,
        value: str | int | float,
        *,
        scope: ContentFilter,
        limit: int,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` whose `key` equals `value`."""
        found = sorted(
            node.id
            for node in self._visible(scope)
            if node.type == type_slug and _same_value(node.attributes.get(key), value)
        )
        return found[:limit]

    async def namesakes(
        self,
        type_slug: str,
        names: Sequence[str],
        *,
        scope: ContentFilter,
    ) -> dict[str, tuple[uuid.UUID, str]]:
        """For each of `names`, one live node of `type_slug` called that."""
        found: dict[str, tuple[uuid.UUID, str]] = {}
        for node in sorted(self._visible(scope), key=lambda n: n.id):
            if node.type == type_slug:
                found.setdefault(fold(node.name), (node.id, node.name))
        return {name: found[fold(name)] for name in names if fold(name) in found}

    async def ids_with_name(
        self,
        type_slug: str,
        name: str,
        *,
        scope: ContentFilter,
        limit: int,
        ignore_case: bool = False,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` named exactly `name`."""

        def same(other: str) -> bool:
            return other.lower() == name.lower() if ignore_case else other == name

        found = sorted(
            node.id
            for node in self._visible(scope)
            if node.type == type_slug and same(node.name)
        )
        return found[:limit]

    async def count_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> int:
        """Count non-deleted nodes of `type_slug` whose attributes contain `key`."""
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
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` holding `key`, ordered by id."""
        nodes = self._with_attribute(type_slug, key, scope=scope, sub_key=sub_key)
        if after is not None:
            nodes = [node for node in nodes if node.id > after]
        return [self._viewed(node, scope) for node in nodes[:limit]]

    async def list_with_item_field(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` whose own overlay defines `key`."""
        nodes = sorted(
            (
                node
                for node in self._visible(scope)
                if node.type == type_slug
                and (after is None or node.id > after)
                and key in ((node.extra_schema or {}).get("properties") or {})
            ),
            key=lambda node: node.id,
        )
        return [self._viewed(node, scope) for node in nodes[:limit]]

    async def list_attribute_values(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        q: str | None = None,
        limit: int = 20,
    ) -> builtins.list[tuple[str, int]]:
        """Distinct string values of `key` on non-deleted nodes of `type_slug`."""
        counts: dict[str, int] = {}
        for node in self._visible(scope):
            if node.type != type_slug:
                continue
            value = node.attributes.get(key)
            if not isinstance(value, str):
                continue
            counts[value] = counts.get(value, 0) + 1
        if q is not None:
            needle = fold(q)
            counts = {v: c for v, c in counts.items() if needle in fold(v)}
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return ordered[:limit]

    async def item_fields(
        self, *, scope: ContentFilter, limit: int, type_slug: str | None = None
    ) -> builtins.list[ItemFieldUse]:
        """List the per-item fields declared in the overlays of live nodes."""
        titles: dict[tuple[str, str], dict[str, int]] = {}
        for node in self._visible(scope):
            if type_slug is not None and node.type != type_slug:
                continue
            properties = (node.extra_schema or {}).get("properties")
            if not isinstance(properties, dict):
                continue
            for key, prop in properties.items():
                meta = prop.get(NAMESPACE) if isinstance(prop, dict) else None
                if not isinstance(meta, dict) or meta.get("archived") is True:
                    continue
                kind = meta.get("kind")
                if not isinstance(kind, str) or kind not in KIND_OPERATORS:
                    continue
                group = titles.setdefault((key, kind), {})
                title = prop.get("title")
                if isinstance(title, str) and title:
                    group[title] = group.get(title, 0) + 1
                else:
                    group.setdefault("", 0)
                    group[""] += 1
        rows = [
            ItemFieldUse(
                key=key,
                kind=kind,
                label=_label(key, group),
                count=sum(group.values()),
            )
            for (key, kind), group in titles.items()
        ]
        rows.sort(key=lambda row: (-row.count, row.key, row.kind))
        return rows[:limit]

    async def count_by_type(
        self,
        *,
        scope: ContentFilter,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        resolved: ResolvedQuery | None = None,
    ) -> builtins.list[TypeCount]:
        """Count live nodes in `scope` per item type; untyped is one `None` row."""
        nodes = (
            self._visible(scope)
            if resolved is None
            else [hit.node for hit in self._matching(scope, resolved)]
        )
        if ids is not None:
            nodes = [node for node in nodes if node.id in ids]
        counts: dict[str | None, int] = {}
        for node in nodes:
            counts[node.type] = counts.get(node.type, 0) + 1
        rows = [TypeCount(type=slug, count=n) for slug, n in counts.items()]
        rows.sort(key=lambda row: (-row.count, row.type is None, row.type or ""))
        return rows

    def _deleted_rows(self, scope: ContentFilter) -> builtins.list[Node]:
        """Soft-deleted nodes in `scope`, newest deleted first (ties by id)."""
        return sorted(
            (
                n
                for n in self._nodes.values()
                if n.deleted_at is not None and scope.covers(n.owner_id)
            ),
            key=lambda n: (n.deleted_at, n.id),
            reverse=True,
        )

    async def get_deleted(
        self, node_id: uuid.UUID, *, scope: ContentFilter
    ) -> Node | None:
        """Return the soft-deleted node with `node_id`, or `None` if live or unseen."""
        return next((n for n in self._deleted_rows(scope) if n.id == node_id), None)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Node]:
        """List soft-deleted nodes in `scope`, one page in the order `page` asks."""
        return page_rows(
            [
                n
                for n in self._deleted_rows(scope)
                if matches_text(q, n.type, close=(n.name,))
            ],
            page,
            id_of=lambda n: n.id,
            values={
                "deleted_at": lambda n: (
                    timestamp_value(n.deleted_at) if n.deleted_at else None
                ),
                "name": lambda n: n.name.lower(),
            },
        )

    async def count_deleted(self, *, scope: ContentFilter) -> int:
        """Return the number of soft-deleted nodes in `scope`."""
        return len(self._deleted_rows(scope))

    async def purge(self, node_id: uuid.UUID) -> None:
        """Hard-delete the node row, live or soft-deleted; an unknown id is a no-op."""
        self._nodes.pop(node_id, None)
        # What the database does with `ON DELETE CASCADE`.
        for key in [k for k in self._favourites if k[1] == node_id]:
            del self._favourites[key]

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Node]:
        """List items soft-deleted before `cutoff`, oldest first (ties by id)."""
        return self._before(cutoff)[:limit]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many items were soft-deleted before `cutoff`, any owner."""
        return len(self._before(cutoff))

    def _before(self, cutoff: datetime) -> builtins.list[Node]:
        """Rows soft-deleted before `cutoff`, oldest first (ties by id)."""
        return sorted(
            (
                row
                for row in self._nodes.values()
                if row.deleted_at is not None and row.deleted_at < cutoff
            ),
            key=lambda row: (row.deleted_at, row.id),
        )

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any item in `scope`, live or soft-deleted, has `type_slug`."""
        return any(
            row.type == type_slug and scope.covers(row.owner_id)
            for row in self._nodes.values()
        )

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every node with no owner or a legacy owner."""
        claimed = [
            row
            for row in self._nodes.values()
            if row.owner_id is None or row.owner_id in legacy_owner_ids
        ]
        for row in claimed:
            row.owner_id = owner_id
        return len(claimed)


def _places(node: Node, field: PointField | None) -> builtins.list[PlacePoint]:
    return [
        point
        for point in points_of(node.attributes)
        if field is None or (point.field, point.sub_key) == (field.key, field.sub_key)
    ]
