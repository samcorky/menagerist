"""The dates of items and connections in order: what a timeline shows."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal

import structlog

from app.modules.graph.application.aggregate_nodes import resolve_group
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_query, utc_today
from app.modules.graph.application.schema_meta import (
    COMPUTED,
    NAMESPACE,
    archived_keys,
    highlighted_values,
    property_value_type,
)
from app.modules.graph.application.type_catalogue import (
    load_edge_types,
    load_node_types,
)
from app.modules.graph.application.type_families import relationship_infos, type_views
from app.modules.graph.domain.aggregate import parse_group_by
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.expression import ValueType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError, QueryWarning
from app.modules.graph.domain.timeline import (
    ConnectionKind,
    DatedValue,
    DateField,
    DateOn,
    LaneCount,
    LaneFilter,
    PeriodCount,
    Span,
    TimelineScale,
    busiest_first,
    is_date,
)
from app.modules.graph.ports.item_covers import ItemCovers  # noqa: TC001
from app.modules.graph.ports.timeline_repository import TimelineOf
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Cursor, InvalidCursorError, SortOrder
from app.shared_kernel.stored_query_limits import value_problem

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator

    from app.modules.graph.ports.timeline_repository import TimelineRepository
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

MAX_EVENTS: Final = 100
# Most lanes listed; how many more there are is said.
MAX_LANES: Final = 500
# Most lanes counted by period at once: those shown side by side and the last two.
MAX_BANDS: Final = 20
# Items with no date are counted up to here.
UNDATED_CAP: Final = 1000
# Under an event: the items named for each kind of connection, and the kinds chosen.
MAX_NAMED: Final = 3
MAX_KINDS: Final = 100
_HIGHLIGHTS: Final = {DateOn.ITEM: "card", DateOn.CONNECTION: "connection"}
_CURSOR_KEYS: Final = ("value", "place")


@dataclass(frozen=True, kw_only=True)
class ChosenField:
    """One date field to show, on whichever types have it."""

    on: DateOn
    key: str
    sub_key: str = ""


@dataclass(kw_only=True)
class WhoseDates:
    """What a timeline is of: the items a condition tree matches, or one item.

    With `about` it is that item's own dates and those of its connections, and the tree
    says which connected items count; `connected` adds the dates of those
    items, where the connection has none of its own.

    `lanes` splits the events into lanes, a grouping as `parse_group_by` reads it, and
    `keep` keeps some lanes' events: for a page of events and a summary's periods, not
    for the items with no date.
    """

    query: Mapping[str, Any]
    about: uuid.UUID | None = None
    connected: bool = False
    field: ChosenField | None = None
    lanes: Mapping[str, Any] | None = None
    keep: LaneFilter | None = None


@dataclass(kw_only=True)
class ListTimelineQuery(WhoseDates):
    """Request for a page of dated events, between two dates if given."""

    span: Span = field(default_factory=Span)
    newest_first: bool = False
    after: Cursor | None = None
    limit: int = 50
    # The kinds of connection to give for each item with a date, in this order.
    connections: Literal["every"] | tuple[ConnectionKind, ...] = ()
    # With `every`, the kinds left out.
    without_connections: tuple[ConnectionKind, ...] = ()


@dataclass(kw_only=True)
class ListTimelineConnectionsQuery(WhoseDates):
    """Request for the kinds of connection the items on a timeline have."""


@dataclass(kw_only=True)
class SummariseTimelineQuery(WhoseDates):
    """Request for how many events each period has."""

    scale: TimelineScale = TimelineScale.YEAR


@dataclass(kw_only=True)
class ListTimelineLanesQuery(WhoseDates):
    """Request for the lanes a timeline splits into, the busiest first."""

    limit: int = 100


@dataclass(kw_only=True)
class SummariseTimelineLanesQuery(WhoseDates):
    """Request for how many events each period has in each of a few lanes."""

    bands: list[LaneFilter] = field(default_factory=list)
    scale: TimelineScale = TimelineScale.MONTH


@dataclass(frozen=True, kw_only=True)
class TimelineBands:
    """How many events each period has in each band, in the order they were asked."""

    bands: list[list[PeriodCount]]
    warnings: list[QueryWarning]


@dataclass(frozen=True, kw_only=True)
class TimelineLanes:
    """Lanes with how many events each has, and how many more there are."""

    lanes: list[LaneCount]
    more: int
    warnings: list[QueryWarning]


@dataclass(kw_only=True)
class ListUndatedQuery(WhoseDates):
    """Request for a page of the matching items that have no date."""

    after: uuid.UUID | None = None
    limit: int = 50


@dataclass(frozen=True, kw_only=True)
class ShownItems:
    """Items to name in an answer, with their cover thumbnails."""

    nodes: dict[uuid.UUID, Node]
    covers: dict[uuid.UUID, str]


@dataclass(frozen=True, kw_only=True)
class ConnectedItems:
    """The first few items an item is connected to in one way, and how many."""

    kind: ConnectionKind
    items: list[Node]
    total: int


@dataclass(frozen=True, kw_only=True)
class EventDetails:
    """What goes under an event: what its holder's type highlights and what it joins."""

    attributes: dict[str, Any]
    connections: list[ConnectedItems]


@dataclass(frozen=True, kw_only=True)
class TimelinePage:
    """Events in order, every item they name, and where the next page starts."""

    events: list[DatedValue]
    # Those of each event, in the same order.
    details: list[EventDetails]
    items: ShownItems
    next: Cursor | None
    warnings: list[QueryWarning]


@dataclass(frozen=True, kw_only=True)
class TimelineSummary:
    """How many events each period with any has, and the matching items with no date."""

    periods: list[PeriodCount]
    undated: int
    undated_capped: bool
    fields: list[DateField]
    warnings: list[QueryWarning]


@dataclass(frozen=True, kw_only=True)
class _Resolved:
    """Whose dates are asked for, and the types of whatever may have them."""

    of: TimelineOf
    # Every date field there is to choose from.
    fields: tuple[DateField, ...]
    warnings: list[QueryWarning]
    schemas: Mapping[DateOn, Mapping[str, Mapping[str, Any]]]
    connection_types: Mapping[str, EdgeType]

    @property
    def undirected(self) -> frozenset[str]:
        """The connection types that read the same from both ends."""
        return frozenset(
            slug for slug, t in self.connection_types.items() if not t.directional
        )

    def in_order(self, kind: ConnectionKind) -> tuple[bool, str, str]:
        """To sort by: what an item is joined to, then what is joined to it."""
        held = self.connection_types.get(kind.type)
        name = kind.type
        if held is not None:
            name = (None if kind.outgoing else held.reverse_label) or held.label
        return (not kind.outgoing, name.casefold(), kind.type)


@dataclass(frozen=True, kw_only=True)
class UndatedPage:
    """Items with no date, and the id to continue after."""

    nodes: list[Node]
    covers: dict[uuid.UUID, str]
    next: uuid.UUID | None
    warnings: list[QueryWarning]


def _date_fields_of(
    on: DateOn, schemas: Mapping[str, Mapping[str, Any]]
) -> Iterator[DateField]:
    """The live date fields of each type, a column of a table included."""
    for slug, schema in schemas.items():
        for key, prop in _live_properties(schema):
            label = _title(prop, key)
            if _holds_a_date(prop):
                yield DateField(on=on, type=slug, key=key, label=label)
            rows = prop.get("items")
            if isinstance(rows, dict):
                for sub_key, column in _live_properties(rows):
                    if _holds_a_date(column):
                        yield DateField(
                            on=on,
                            type=slug,
                            key=key,
                            sub_key=sub_key,
                            label=f"{label}: {_title(column, sub_key)}",
                        )


def _title(prop: Mapping[str, Any], key: str) -> str:
    title = prop.get("title")
    return title if isinstance(title, str) and title.strip() else key


def _holds_a_date(prop: dict[str, Any]) -> bool:
    """Whether a field's own values are dates; a computed one has none stored."""
    meta = prop.get(NAMESPACE)
    computed = isinstance(meta, dict) and meta.get("kind") == COMPUTED
    return not computed and property_value_type(prop) in (
        ValueType.DATE,
        ValueType.PARTIAL_DATE,
    )


def _live_properties(
    schema: Mapping[str, Any],
) -> Iterator[tuple[str, dict[str, Any]]]:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return
    gone = archived_keys(dict(schema))
    for key, prop in properties.items():
        if key not in gone and isinstance(prop, dict):
            yield key, prop


class _TimelineRead[Q: WhoseDates, R](QueryHandler[GraphRepos, Q, R]):
    """What the three reads share: whose dates, from which fields."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
        item_covers: ItemCovers | None = None,
    ) -> None:
        super().__init__(repos, guard)
        self._today = today
        self._item_covers = item_covers

    @property
    def _timeline(self) -> TimelineRepository:
        timeline = self._repos.timeline
        if timeline is None:
            msg = "This bundle of repositories has no timeline."
            raise RuntimeError(msg)
        return timeline

    async def _of(self, query: WhoseDates, scope: ContentFilter) -> _Resolved:
        """Resolve whose dates are asked for.

        Raises:
            InvalidQueryError: For a malformed query.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        if (
            query.about is not None
            and await self._repos.nodes.get(query.about, scope=scope) is None
        ):
            raise NodeNotFoundError(f"Node {query.about} not found")
        resolved, warnings = await prepare_query(
            self._repos, query.query, self._today(), scope=scope
        )
        items, families = type_views(await load_node_types(self._repos, scope))
        connection_types = await load_edge_types(self._repos, scope)
        connections, _ = type_views(connection_types)
        chosen = query.field
        every = (
            *_date_fields_of(DateOn.ITEM, items),
            *_date_fields_of(DateOn.CONNECTION, connections),
        )
        extra_keys: frozenset[str] | None = None
        fields = every
        if chosen is not None:
            wanted = (chosen.on, chosen.key, chosen.sub_key)
            fields = tuple(f for f in every if (f.on, f.key, f.sub_key) == wanted)
            own = chosen.on is DateOn.ITEM and not chosen.sub_key
            extra_keys = frozenset({chosen.key} if own else ())
        lanes = None
        if query.lanes is not None:
            grouping = parse_group_by(query.lanes, "lanes")
            if grouping.by == "connection":
                raise InvalidQueryError(
                    "Lanes are of items: by a field, type, tag or related item.",
                    path="lanes",
                )
            lanes = resolve_group(
                grouping,
                items,
                families,
                relationship_infos(connection_types),
                "lanes",
            )
            if lanes is None:
                lost = "relationship" if grouping.by == "related" else "field"
                warnings.append(QueryWarning("lanes", f"That {lost} no longer exists."))
        return _Resolved(
            of=TimelineOf(
                fields=fields,
                resolved=resolved,
                about=query.about,
                connected=query.connected,
                extra_keys=extra_keys,
                lanes=lanes,
                keep=query.keep if lanes is not None else None,
            ),
            fields=every,
            warnings=warnings,
            schemas={DateOn.ITEM: items, DateOn.CONNECTION: connections},
            connection_types={str(t.slug): t for t in connection_types},
        )

    async def _shown(
        self, ids: Iterable[uuid.UUID | None], actor: Actor, scope: ContentFilter
    ) -> ShownItems:
        wanted = list({i for i in ids if i is not None})
        if not wanted:
            return ShownItems(nodes={}, covers={})
        nodes = await self._nodes(wanted, scope)
        covers = (
            await self._item_covers.thumbnails(list(nodes), actor)
            if self._item_covers is not None
            else {}
        )
        return ShownItems(
            nodes=nodes,
            covers={i: cover.url for i, cover in covers.items()},
        )

    async def _nodes(
        self, ids: Collection[uuid.UUID], scope: ContentFilter
    ) -> dict[uuid.UUID, Node]:
        nodes = await self._repos.nodes.list(
            scope=scope, after=None, limit=len(ids), ids=list(ids)
        )
        return {n.id: n for n in nodes}


class ListTimeline(_TimelineRead[ListTimelineQuery, TimelinePage]):
    """List the dates of the matching items and their connections, in order."""

    async def _handle(self, query: ListTimelineQuery, actor: Actor) -> TimelinePage:
        """Return a page of events after `query.after`.

        Raises:
            InvalidQueryError: For a malformed query, date or limit.
            InvalidCursorError: If the cursor is from a list in another order.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        if not 1 <= query.limit <= MAX_EVENTS:
            raise InvalidQueryError(
                f"The limit must be 1 to {MAX_EVENTS}.", path="limit"
            )
        for end in ("start", "end"):
            bound = getattr(query.span, end)
            if bound is not None and not is_date(bound):
                raise InvalidQueryError(
                    "Use a year, a month or a day: 1984, 1984-03 or 1984-03-12.",
                    path=end,
                )
        _check_connections(query)
        order = SortOrder.DESC if query.newest_first else SortOrder.ASC
        after = _resume(query.after, order)
        scope = self.scope(actor)
        asked = await self._of(query, scope)
        found = await self._timeline.events(
            asked.of,
            scope=scope,
            span=query.span,
            limit=query.limit + 1,
            newest_first=query.newest_first,
            after=after,
        )
        events = found[: query.limit]
        more = len(found) > query.limit
        shown = await self._shown(
            (
                i
                for e in events
                for i in (
                    (e.holder_id,)
                    if e.field.on is DateOn.ITEM
                    else (e.source_id, e.target_id)
                )
            ),
            actor,
            scope,
        )
        held = {i: node.attributes for i, node in shown.nodes.items()}
        dated = {e.holder_id for e in events if e.field.on is DateOn.CONNECTION}
        if dated:
            edges = await self._repos.edges.with_ids(dated, scope=scope)
            held |= {edge.id: edge.attributes for edge in edges}
        joined = await self._joined(query, events, asked, scope)
        logger.debug("timeline listed", events=len(events))
        return TimelinePage(
            events=[_labelled(e, asked.fields, shown.nodes) for e in events],
            details=[
                EventDetails(
                    attributes=_beside(
                        e,
                        highlighted_values(
                            asked.schemas[e.field.on].get(e.field.type, {}),
                            _HIGHLIGHTS[e.field.on],
                            held.get(e.holder_id, {}),
                        ),
                    ),
                    connections=joined.get(e.holder_id, []),
                )
                for e in events
            ],
            items=shown,
            next=_position(events[-1], order) if more else None,
            warnings=asked.warnings,
        )

    async def _joined(
        self,
        query: ListTimelineQuery,
        events: Iterable[DatedValue],
        asked: _Resolved,
        scope: ContentFilter,
    ) -> dict[uuid.UUID, list[ConnectedItems]]:
        """What each item with a date is connected to, in the ways asked for.

        The item the timeline is about has none here, and is not named by another's.
        """
        items = {
            e.holder_id
            for e in events
            if e.field.on is DateOn.ITEM and e.holder_id != query.about
        }
        if not items or not query.connections:
            return {}
        undirected = asked.undirected

        def known(chosen: Iterable[ConnectionKind]) -> list[ConnectionKind]:
            # One that reads the same both ways is only known as outgoing.
            return list(
                dict.fromkeys(
                    replace(kind, outgoing=True) if kind.type in undirected else kind
                    for kind in chosen
                )
            )

        kinds = None if query.connections == "every" else known(query.connections)
        left_out = set(known(query.without_connections))
        found = await self._timeline.joined(
            items,
            scope=scope,
            each=MAX_NAMED,
            kinds=kinds,
            undirected=undirected,
            without=query.about,
        )
        found = [one for one in found if one.kind not in left_out]
        found.sort(
            key=lambda one: (
                asked.in_order(one.kind) if kinds is None else kinds.index(one.kind)
            )
        )
        named = await self._nodes({i for one in found for i in one.joined}, scope)
        joined: dict[uuid.UUID, list[ConnectedItems]] = {}
        for one in found:
            joined.setdefault(one.item_id, []).append(
                ConnectedItems(
                    kind=one.kind,
                    items=[named[i] for i in one.joined if i in named],
                    total=one.total,
                )
            )
        return joined


class ListTimelineConnections(
    _TimelineRead[ListTimelineConnectionsQuery, list[ConnectionKind]]
):
    """List the kinds of connection there are to show under a timeline's events."""

    async def _handle(
        self, query: ListTimelineConnectionsQuery, actor: Actor
    ) -> list[ConnectionKind]:
        """Return the kinds in the order they are shown.

        Raises:
            InvalidQueryError: For a malformed query.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        scope = self.scope(actor)
        asked = await self._of(query, scope)
        kinds = await self._timeline.kinds(
            asked.of, scope=scope, undirected=asked.undirected
        )
        return sorted(kinds, key=asked.in_order)


class SummariseTimeline(_TimelineRead[SummariseTimelineQuery, TimelineSummary]):
    """Count the events in each period, and the matching items that have none."""

    async def _handle(
        self, query: SummariseTimelineQuery, actor: Actor
    ) -> TimelineSummary:
        """Return the counts, and the date fields there are to choose from.

        Raises:
            InvalidQueryError: For a malformed query.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        scope = self.scope(actor)
        asked = await self._of(query, scope)
        periods = await self._timeline.counts(asked.of, scope=scope, scale=query.scale)
        undated = await self._timeline.undated(
            asked.of, scope=scope, limit=UNDATED_CAP + 1
        )
        return TimelineSummary(
            periods=periods,
            undated=min(len(undated), UNDATED_CAP),
            undated_capped=len(undated) > UNDATED_CAP,
            fields=list(asked.fields),
            warnings=asked.warnings,
        )


class ListTimelineLanes(_TimelineRead[ListTimelineLanesQuery, TimelineLanes]):
    """List the lanes a timeline splits into, with how many events each has."""

    async def _handle(
        self, query: ListTimelineLanesQuery, actor: Actor
    ) -> TimelineLanes:
        """Return the busiest lanes first, the lane of events in no other last.

        That lane is there whatever the limit, which counts the others.

        Raises:
            InvalidQueryError: For a malformed query, a field that cannot name lanes,
                or a limit out of range.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        if not 1 <= query.limit <= MAX_LANES:
            raise InvalidQueryError(
                f"The limit must be 1 to {MAX_LANES}.", path="limit"
            )
        if query.lanes is None:
            raise InvalidQueryError("Say what the lanes are.", path="lanes")
        scope = self.scope(actor)
        asked = await self._of(query, scope)
        if asked.of.lanes is None:
            return TimelineLanes(lanes=[], more=0, warnings=asked.warnings)
        found = busiest_first(await self._timeline.lanes(asked.of, scope=scope))
        named = [c for c in found if c.lane.key is not None]
        # The lane of events in no other is always there, beyond the limit.
        keyless = [c for c in found if c.lane.key is None]
        return TimelineLanes(
            lanes=named[: query.limit] + keyless,
            more=max(len(named) - query.limit, 0),
            warnings=asked.warnings,
        )


class SummariseTimelineLanes(_TimelineRead[SummariseTimelineLanesQuery, TimelineBands]):
    """Count the events in each period of each of a few lanes, to lay them in bands."""

    async def _handle(
        self, query: SummariseTimelineLanesQuery, actor: Actor
    ) -> TimelineBands:
        """Return each band's periods with any events, the earliest first.

        A band keeps the events of some lanes, as `keep` would. With lanes by a field
        that has gone, every band is empty and a warning says so.

        Raises:
            InvalidQueryError: For a malformed query, a field that cannot name lanes,
                or no bands or too many.
            NodeNotFoundError: If `about` is not one of the caller's live items.
        """
        if query.lanes is None:
            raise InvalidQueryError("Say what the lanes are.", path="lanes")
        if not 1 <= len(query.bands) <= MAX_BANDS:
            raise InvalidQueryError(f"Ask for 1 to {MAX_BANDS} bands.", path="bands")
        scope = self.scope(actor)
        asked = await self._of(replace(query, keep=None), scope)
        if asked.of.lanes is None:
            bands: list[list[PeriodCount]] = [[] for _ in query.bands]
        else:
            bands = await self._timeline.band_counts(
                asked.of, scope=scope, scale=query.scale, bands=query.bands
            )
        return TimelineBands(bands=bands, warnings=asked.warnings)


class ListUndated(_TimelineRead[ListUndatedQuery, UndatedPage]):
    """List the matching items that have no date to place them by."""

    async def _handle(self, query: ListUndatedQuery, actor: Actor) -> UndatedPage:
        """Return a page of items after `query.after`, by id.

        Raises:
            InvalidQueryError: For a malformed query, or a limit out of range.
        """
        if not 1 <= query.limit <= MAX_EVENTS:
            raise InvalidQueryError(
                f"The limit must be 1 to {MAX_EVENTS}.", path="limit"
            )
        scope = self.scope(actor)
        asked = await self._of(query, scope)
        ids = await self._timeline.undated(
            asked.of, scope=scope, limit=query.limit + 1, after=query.after
        )
        page = ids[: query.limit]
        shown = await self._shown(page, actor, scope)
        return UndatedPage(
            nodes=[shown.nodes[i] for i in page if i in shown.nodes],
            covers=shown.covers,
            next=page[-1] if len(ids) > query.limit else None,
            warnings=asked.warnings,
        )


def _labelled(
    event: DatedValue, fields: Iterable[DateField], nodes: Mapping[uuid.UUID, Node]
) -> DatedValue:
    """The event with what its field is called: by its type, or by the item alone."""
    named = next((f for f in fields if f == event.field), None)
    if named is None:
        node = nodes.get(event.holder_id)
        properties = ((node and node.extra_schema) or {}).get("properties", {})
        label = _title(properties.get(event.field.key, {}), event.field.key)
        named = replace(event.field, label=label)
    return replace(event, field=named)


def _check_connections(query: ListTimelineQuery) -> None:
    chosen = () if query.connections == "every" else query.connections
    for path, kinds in (
        ("connections", chosen),
        ("without_connections", query.without_connections),
    ):
        if len(kinds) > MAX_KINDS:
            raise InvalidQueryError(
                f"Give at most {MAX_KINDS} kinds of connection.", path=path
            )
        for n, kind in enumerate(kinds):
            if problem := value_problem(kind.type, "A connection type"):
                raise InvalidQueryError(problem, path=f"{path}[{n}]")


def _beside(event: DatedValue, values: dict[str, Any]) -> dict[str, Any]:
    """The values without the event's date; of the table it is in, only its row."""
    key, sub_key = event.field.key, event.field.sub_key
    rows = values.pop(key, None)
    if not sub_key or not isinstance(rows, list):
        return values
    # Read apart from the date, so the row may have been taken out since.
    row = rows[event.position - 1] if 0 < event.position <= len(rows) else None
    if isinstance(row, dict):
        values[key] = [
            {column: held for column, held in row.items() if column != sub_key}
        ]
    return values


def _position(event: DatedValue, order: SortOrder) -> Cursor:
    return Cursor(
        sort=_CURSOR_KEYS,
        order=(order, order),
        values=(event.value, event.place),
        id=event.holder_id,
    )


def _is_storable(text: str) -> bool:
    """Whether Postgres would take `text`: valid UTF-8 with no NUL."""
    return value_problem(text, "It") is None


def _resume(after: Cursor | None, order: SortOrder) -> DatedValue | None:
    """The event a cursor stands for: only what orders it matters."""
    if after is None:
        return None
    if after.sort != _CURSOR_KEYS or after.order != (order, order):
        raise InvalidCursorError("The page cursor is from a different sort or order.")
    match after.values:
        case (str(value), str(place)) if is_date(value) and _is_storable(place):
            key, _, rest = place.partition("/")
            sub_key, _, position = rest.rpartition(":")
            if position.isascii() and position.isdigit() and len(position) <= 9:
                return DatedValue(
                    value=value,
                    holder_id=after.id,
                    field=DateField(on=DateOn.ITEM, type="", key=key, sub_key=sub_key),
                    position=int(position),
                )
    raise InvalidCursorError("The page cursor is not valid.")
