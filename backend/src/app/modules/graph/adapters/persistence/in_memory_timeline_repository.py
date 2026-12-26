from typing import TYPE_CHECKING, Any

from app.modules.graph.domain.timeline import (
    DatedValue,
    DateField,
    DateOn,
    PeriodCount,
    Span,
    TimelineScale,
    count_periods,
    is_date,
)

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Iterator, Mapping

    from app.modules.graph.adapters.persistence.in_memory_node_repository import (
        InMemoryNodeRepository,
    )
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
        if of.about is not None:
            ends = {i for e in edges.values() for i in (e.source_id, e.target_id)}
            items = {of.about, *(ends if of.connected else ())}
        holders: list[tuple[DateOn, Any]] = [
            *((DateOn.ITEM, node) for node in self._nodes.live(items, scope)),
            *((DateOn.CONNECTION, edge) for edge in edges.values()),
        ]
        for on, holder in holders:
            for field in of.fields:
                if (field.on, field.type) != (on, holder.type):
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
            (d for d in self._dates(of, scope) if span.holds(d.value)),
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
        return count_periods((d.value for d in self._dates(of, scope)), scale)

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
