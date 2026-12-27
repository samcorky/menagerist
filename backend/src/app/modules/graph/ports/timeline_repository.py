import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from app.modules.graph.domain.aggregate import ResolvedGroup
from app.modules.graph.domain.query import ResolvedQuery
from app.modules.graph.domain.timeline import DateField, LaneFilter

if TYPE_CHECKING:
    import builtins
    from collections.abc import Collection, Sequence

    from app.modules.graph.domain.timeline import (
        ConnectionKind,
        DatedValue,
        JoinedItems,
        LaneCount,
        PeriodCount,
        Span,
        TimelineScale,
    )
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class TimelineOf:
    """Whose dates a timeline has.

    Those in `fields`, on the items `resolved` matches and on the connections with such
    an item at either end. With `about` it is one item's: its own and those of its
    connections, where `resolved` says which connected items count. `connected` adds the
    dates of the items themselves, where the connection has none of its own.

    An item can have date fields of its own beyond its type's (`Node.extra_schema`).
    `extra_keys` keeps to the ones called that; `None` counts them all.

    With `lanes` each event is in the lanes of the item it is on, or of the items at
    both ends of its connection. A connection of the kind a lane of related items
    follows is in the lane of the item at its far end alone: a signature is under the
    person who signed. An event in none is in the lane with no key. `keep` keeps the
    events of some lanes, for `events` and `counts`.
    """

    fields: tuple[DateField, ...]
    resolved: ResolvedQuery
    about: uuid.UUID | None = None
    connected: bool = False
    extra_keys: frozenset[str] | None = None
    lanes: ResolvedGroup | None = None
    keep: LaneFilter | None = None


class TimelineRepository(Protocol):
    """Reads the dates that live items and connections hold.

    A connection counts only while the items at both its ends are live and in scope. A
    value that is not a date, whatever its field says, is passed over.
    """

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
        """Return the dates inside `span` in order, up to `limit`, following `after`.

        They are ordered by `DatedValue.sort_key`, the other way round with
        `newest_first`. With `of.lanes` each says its lanes.
        """
        ...

    async def counts(
        self, of: TimelineOf, *, scope: ContentFilter, scale: TimelineScale
    ) -> builtins.list[PeriodCount]:
        """Return how many dates each period with any has, the earliest first."""
        ...

    async def lanes(
        self, of: TimelineOf, *, scope: ContentFilter
    ) -> builtins.list[LaneCount]:
        """Return each lane with any events, with how many and its first and last date.

        Every lane, whatever `keep` says, in no particular order. `of.lanes` is set.
        """
        ...

    async def band_counts(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        scale: TimelineScale,
        bands: Sequence[LaneFilter],
    ) -> builtins.list[builtins.list[PeriodCount]]:
        """Return the periods of the events each of `bands` keeps, in the same order.

        As `counts` would with each as `keep`, which is not read. `of.lanes` is set.
        """
        ...

    async def undated(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        limit: int,
        after: uuid.UUID | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Return matching items with no date, by id, up to `limit`, following `after`.

        One whose connection has a date has one. With `about` there are none to tell.
        """
        ...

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
        """Return what each of the items is connected to, kind by kind.

        The first `each` items of a kind, in the order they were connected, and how many
        there are, one connected twice counted once. Only those `kinds`, or every one if
        `None`. The types in `undirected` read the same from both ends. `without` leaves
        one item out.
        """
        ...

    async def kinds(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        undirected: Collection[str] = (),
    ) -> builtins.list[ConnectionKind]:
        """Return the kinds of connection `joined` can find for the timeline's items.

        Those are the items with a date of their own; with `about`, the ones it is
        connected to. In no particular order.
        """
        ...
