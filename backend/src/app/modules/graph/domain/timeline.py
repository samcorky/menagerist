"""What a timeline is made of: the dates items and connections hold, in order."""

import re
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

if TYPE_CHECKING:
    from collections.abc import Iterable

_DATE: Final = re.compile(PARTIAL_DATE_PATTERN)
# The kinds of field whose values are dates: a whole one, or as much of one as is known.
DATE_KINDS: Final = frozenset({"date", "partialdate"})


class DateOn(StrEnum):
    """What holds a date."""

    ITEM = "item"
    CONNECTION = "connection"


class TimelineScale(StrEnum):
    """How long each period of a summary is."""

    DECADE = "decade"
    YEAR = "year"
    MONTH = "month"


@dataclass(frozen=True, kw_only=True)
class DateField:
    """A field that holds a date: a type's own, or a column of one of its tables.

    A field that one item has beyond its type's has that item's type, or none.
    """

    on: DateOn
    type: str
    key: str
    sub_key: str = ""
    # What people call it. Not part of which field it is.
    label: str = field(default="", compare=False)


@dataclass(frozen=True, kw_only=True)
class DatedValue:
    """One date, and what holds it: an item, or a connection between two.

    `value` is a year, a month or a day, as it was written. `position` is the row of a
    table, counted from 1; 0 is a field of its own.
    """

    value: str
    holder_id: uuid.UUID
    field: DateField
    position: int = 0
    # The ends of a connection; None for an item, unless it is there through one, whose
    # type is then in `through`.
    source_id: uuid.UUID | None = None
    target_id: uuid.UUID | None = None
    through: str | None = None
    # The lanes it is in, when a timeline is split into lanes; one with no key for none.
    lanes: tuple[Lane, ...] = ()

    @property
    def place(self) -> str:
        """Which of the holder's dates this is, to tell and to order them."""
        return f"{self.field.key}/{self.field.sub_key}:{self.position:06d}"

    @property
    def sort_key(self) -> tuple[str, uuid.UUID, str]:
        """In time order, a year on its own before its months and they before days."""
        return self.value, self.holder_id, self.place


@dataclass(frozen=True, kw_only=True)
class Lane:
    """One lane a timeline is split into: a group of its items, named by `key`.

    `key` is as a grouping's (`GroupBy`) is; `None` is the lane of events in no other.
    A lane of related items has the item's name as `label`.
    """

    key: str | None
    label: str | None = None


@dataclass(frozen=True, kw_only=True)
class LaneFilter:
    """Which lanes' events to keep: those in `keys`, and any in a lane not in `beyond`.

    `None` among `keys` keeps the events in no lane. `beyond` keeps what a few chosen
    lanes leave over, so an event in one of them and in another is kept too.
    """

    keys: frozenset[str | None] = frozenset()
    beyond: frozenset[str] | None = None

    def keeps(self, lanes: Iterable[Lane]) -> bool:
        """Whether an event in `lanes` is kept."""
        keys = {lane.key for lane in lanes}
        named = keys - {None}
        if not named:
            keys = {None}
        return bool(keys & self.keys) or (
            self.beyond is not None and bool(named - self.beyond)
        )


@dataclass(frozen=True, kw_only=True)
class LaneCount:
    """How many events one lane has, and its first and last date."""

    lane: Lane
    count: int
    first: str
    last: str


def lanes_in_order(found: Iterable[Lane]) -> tuple[Lane, ...]:
    """The lanes an event is in, each once, by name; the one with no key for none."""
    named = {lane.key: lane for lane in found if lane.key is not None}
    if not named:
        return (Lane(key=None),)
    return tuple(
        sorted(
            named.values(),
            key=lambda lane: (
                (lane.label or lane.key or "").casefold(),
                lane.key or "",
            ),
        )
    )


def busiest_first(lanes: Iterable[LaneCount]) -> list[LaneCount]:
    """The lanes with the most events first; the lane of events in no other last.

    Ties go by name, then key, so the order is the same however they were counted.
    """
    return sorted(
        lanes,
        key=lambda c: (
            c.lane.key is None,
            -c.count,
            (c.lane.label or c.lane.key or "").casefold(),
            c.lane.key or "",
        ),
    )


@dataclass(frozen=True, kw_only=True)
class ConnectionKind:
    """A connection type as read from one of its ends.

    One that reads the same both ways is always `outgoing`.
    """

    type: str
    outgoing: bool = True


@dataclass(frozen=True, kw_only=True)
class JoinedItems:
    """The first few items that one item is connected to in one way, and how many."""

    item_id: uuid.UUID
    kind: ConnectionKind
    joined: tuple[uuid.UUID, ...]
    total: int


@dataclass(frozen=True, kw_only=True)
class Span:
    """The part of time to look at: from and to a year, month or day, both included."""

    start: str | None = None
    end: str | None = None

    def holds(self, value: str) -> bool:
        """Whether `value` is inside; one less exact than an end counts as its start."""
        return (self.start is None or first_day_of(value) >= self.start) and (
            self.end is None or value[: len(self.end)] <= self.end
        )


@dataclass(frozen=True, kw_only=True)
class PeriodCount:
    """How many dates are in one period.

    `start` is `1980` for that decade or year, or `1984-03`. In a summary by month a
    date that says only its year is counted under the year.
    """

    start: str
    count: int


def first_day_of(value: str) -> str:
    """The first day of a year or a month; a day as it is."""
    return value + "-01-01"[len(value) - 4 :]


def is_date(value: object) -> bool:
    """Whether `value` is a year, a month or a day."""
    return isinstance(value, str) and _DATE.fullmatch(value) is not None


def period_of(value: str, scale: TimelineScale) -> str:
    """The start of the period `value` is in."""
    if scale is TimelineScale.DECADE:
        return f"{value[:3]}0"
    return value[:4] if scale is TimelineScale.YEAR else value[:7]


def count_periods(values: Iterable[str], scale: TimelineScale) -> list[PeriodCount]:
    """How many of `values` are in each period that has any, the earliest first."""
    counts: dict[str, int] = {}
    for value in values:
        start = period_of(value, scale)
        counts[start] = counts.get(start, 0) + 1
    return [PeriodCount(start=start, count=counts[start]) for start in sorted(counts)]
