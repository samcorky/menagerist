from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal

from app.modules.graph.adapters.persistence.aggregate_eval import group_members
from app.modules.graph.application.schema_meta import NAMESPACE
from app.modules.graph.domain.timeline import (
    DATE_KINDS,
    ConnectionKind,
    DatedValue,
    DateField,
    DateOn,
    JoinedItems,
    Lane,
    LaneCount,
    PeriodCount,
    Span,
    TimelineScale,
    count_periods,
    is_date,
    lanes_in_order,
)

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence

    from app.modules.graph.adapters.persistence.in_memory_node_repository import (
        InMemoryNodeRepository,
    )
    from app.modules.graph.domain.aggregate import ResolvedGroup
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.timeline import LaneFilter
    from app.modules.graph.ports.timeline_repository import TimelineOf
    from app.shared_kernel.content_filter import ContentFilter


def _held(
    attributes: Mapping[str, Any], field: DateField
) -> Iterator[tuple[int, object]]:
    """What `field` holds, with the row of a table each value is in."""
    value = attributes.get(field.key)
    if not field.sub_key:
        yield 0, value
    elif isinstance(value, list):
        for position, row in enumerate(value, start=1):
            if isinstance(row, dict):
                yield position, row.get(field.sub_key)


def _beyond_type(item: Node, of: TimelineOf) -> Iterator[DateField]:
    """The date fields that one item has beyond its type's."""
    properties = (item.extra_schema or {}).get("properties")
    if not isinstance(properties, dict):
        return
    for key, prop in properties.items():
        meta = prop.get(NAMESPACE) if isinstance(prop, dict) else None
        field = DateField(on=DateOn.ITEM, type=item.type or "", key=key)
        if (
            isinstance(meta, dict)
            and meta.get("kind") in DATE_KINDS
            and meta.get("archived") is not True
            and field not in of.fields
            and (of.extra_keys is None or key in of.extra_keys)
        ):
            yield field


def _read(
    holder: Node | Edge, fields: Iterable[DateField], on: DateOn
) -> Iterator[DatedValue]:
    """The dates that one item or connection holds in `fields`."""
    for field in fields:
        if (field.on, field.type) != (on, holder.type or ""):
            continue
        for position, value in _held(holder.attributes, field):
            if is_date(value):
                yield DatedValue(
                    value=str(value),
                    holder_id=holder.id,
                    field=field,
                    position=position,
                    source_id=getattr(holder, "source_id", None),
                    target_id=getattr(holder, "target_id", None),
                )


class InMemoryTimelineRepository:
    """`TimelineRepository` over the in-memory items and connections, for tests."""

    def __init__(self, nodes: InMemoryNodeRepository) -> None:
        self._nodes = nodes

    def _dates(self, of: TimelineOf, scope: ContentFilter) -> Iterator[DatedValue]:
        matching = self._nodes.matching_ids(scope, of.resolved)
        items = set(matching)
        edges = {
            edge.id: edge
            for node_id in ([of.about] if of.about else matching)
            for edge, far in self._nodes.connected(node_id, scope)
            if of.about is None or far.id in matching
        }
        on_connections = [
            dated
            for edge in edges.values()
            for dated in _read(edge, of.fields, DateOn.CONNECTION)
        ]
        through: dict[uuid.UUID, Edge] = {}
        if of.about is not None:
            if of.connected:
                have = {dated.holder_id for dated in on_connections}
                for edge in sorted(edges.values(), key=lambda e: e.id):
                    ends = {edge.source_id, edge.target_id} - {of.about}
                    for far in ends if edge.id not in have else ():
                        # The first connection speaks for an item joined twice.
                        through.setdefault(far, edge)
            items = {of.about, *through}
        yield from on_connections
        for node in self._nodes.live(items, scope):
            joined = through.get(node.id)
            for dated in _read(
                node, (*of.fields, *_beyond_type(node, of)), DateOn.ITEM
            ):
                yield (
                    dated
                    if joined is None
                    else replace(
                        dated,
                        source_id=joined.source_id,
                        target_id=joined.target_id,
                        through=joined.type,
                    )
                )

    def _lanes(
        self, dated: DatedValue, group: ResolvedGroup, scope: ContentFilter
    ) -> tuple[Lane, ...]:
        """The lanes one event is in."""
        info, direction = group.related, group.group.direction
        if group.group.by == "related" and dated.field.on is DateOn.CONNECTION:
            assert info is not None
            # A connection of the kind the lanes follow: the item at its far end.
            sides: tuple[tuple[uuid.UUID | None, Literal["out", "in"]], ...] = (
                (dated.target_id, "out"),
                (dated.source_id, "in"),
            )
            far = [
                end
                for end, side in sides
                if dated.field.type in info.ends_at(side, direction)
            ]
            if far:
                return lanes_in_order(
                    Lane(key=str(node.id), label=node.name)
                    for node in self._nodes.live(
                        {end for end in far if end is not None}, scope
                    )
                )
        ends = (
            (dated.holder_id,)
            if dated.field.on is DateOn.ITEM
            else (dated.source_id, dated.target_id)
        )
        return lanes_in_order(
            Lane(key=key, label=label)
            for node in self._nodes.live({e for e in ends if e is not None}, scope)
            for key, label in group_members(
                node, group, lambda n: self._nodes.connected(n.id, scope)
            )
        )

    def _laned(self, of: TimelineOf, scope: ContentFilter) -> Iterator[DatedValue]:
        """The dates, each with its lanes when there are any, as `keep` keeps them."""
        for dated in self._dates(of, scope):
            if of.lanes is None:
                yield dated
                continue
            laned = replace(dated, lanes=self._lanes(dated, of.lanes, scope))
            if of.keep is None or of.keep.keeps(laned.lanes):
                yield laned

    async def events(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        span: Span,
        limit: int,
        newest_first: bool = False,
        after: DatedValue | None = None,
    ) -> builtins.list[DatedValue]:
        """Return the dates inside `span` in order, up to `limit`, following `after`."""
        found = sorted(
            (d for d in self._laned(of, scope) if span.holds(d.value)),
            key=lambda d: d.sort_key,
            reverse=newest_first,
        )
        if after is not None:
            last = after.sort_key
            found = [
                d
                for d in found
                if (d.sort_key < last if newest_first else d.sort_key > last)
            ]
        return found[:limit]

    async def counts(
        self, of: TimelineOf, *, scope: ContentFilter, scale: TimelineScale
    ) -> builtins.list[PeriodCount]:
        """Return how many dates each period with any has, the earliest first."""
        return count_periods((d.value for d in self._laned(of, scope)), scale)

    async def band_counts(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        scale: TimelineScale,
        bands: Sequence[LaneFilter],
    ) -> builtins.list[builtins.list[PeriodCount]]:
        """Return the periods of the events each of `bands` keeps, in the same order."""
        laned = [*self._laned(replace(of, keep=None), scope)]
        return [
            count_periods((d.value for d in laned if band.keeps(d.lanes)), scale)
            for band in bands
        ]

    async def lanes(
        self, of: TimelineOf, *, scope: ContentFilter
    ) -> builtins.list[LaneCount]:
        """Return each lane with any events, with how many and its first and last."""
        found: dict[str | None, builtins.list[str]] = {}
        named: dict[str | None, Lane] = {}
        for dated in self._laned(replace(of, keep=None), scope):
            for lane in dated.lanes:
                named.setdefault(lane.key, lane)
                found.setdefault(lane.key, []).append(dated.value)
        return [
            LaneCount(
                lane=named[key], count=len(values), first=min(values), last=max(values)
            )
            for key, values in found.items()
        ]

    async def undated(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        limit: int,
        after: uuid.UUID | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Return matching items with no date, by id, up to `limit`, after `after`."""
        if of.about is not None:
            return []
        dated: set[uuid.UUID | None] = set()
        for d in self._dates(of, scope):
            if d.field.on is DateOn.ITEM:
                dated.add(d.holder_id)
            else:
                dated |= {d.source_id, d.target_id}
        return sorted(
            node_id
            for node_id in self._nodes.matching_ids(scope, of.resolved)
            if node_id not in dated and (after is None or node_id > after)
        )[:limit]

    def _joined(
        self,
        item_id: uuid.UUID,
        scope: ContentFilter,
        undirected: Collection[str],
        without: uuid.UUID | None,
    ) -> dict[ConnectionKind, builtins.list[uuid.UUID]]:
        """What an item is connected to in each way, in the order it was connected."""
        found: dict[ConnectionKind, builtins.list[uuid.UUID]] = {}
        pairs = self._nodes.connected(item_id, scope)
        for edge, far in sorted(pairs, key=lambda pair: pair[0].id):
            if far.id == without:
                continue
            kind = ConnectionKind(
                type=edge.type,
                outgoing=edge.source_id == item_id or edge.type in undirected,
            )
            items = found.setdefault(kind, [])
            if far.id not in items:
                items.append(far.id)
        return found

    async def joined(
        self,
        item_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        each: int,
        kinds: Collection[ConnectionKind] | None = None,
        undirected: Collection[str] = (),
        without: uuid.UUID | None = None,
    ) -> builtins.list[JoinedItems]:
        """Return what each of the items is connected to, a kind at a time."""
        return [
            JoinedItems(
                item_id=item_id, kind=kind, joined=tuple(far[:each]), total=len(far)
            )
            for item_id in item_ids
            for kind, far in self._joined(item_id, scope, undirected, without).items()
            if kinds is None or kind in kinds
        ]

    async def kinds(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        undirected: Collection[str] = (),
    ) -> builtins.list[ConnectionKind]:
        """Return the kinds of connection the timeline's items have."""
        items = {
            dated.holder_id
            for dated in self._dates(of, scope)
            if dated.field.on is DateOn.ITEM and dated.holder_id != of.about
        }
        return list(
            {
                kind
                for item_id in items
                for kind in self._joined(item_id, scope, undirected, of.about)
            }
        )
