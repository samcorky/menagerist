"""The dates of items and connections in order: what a timeline shows."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any, ClassVar, Final

import structlog

from app.modules.graph.application.field_kinds import kind_of
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_query, utc_today
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.application.type_catalogue import (
    load_edge_types,
    load_node_types,
)
from app.modules.graph.application.type_families import type_views
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError, QueryWarning
from app.modules.graph.domain.timeline import (
    DATE_KINDS,
    DatedValue,
    DateField,
    DateOn,
    PeriodCount,
    Span,
    TimelineScale,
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

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from app.modules.graph.ports.timeline_repository import TimelineRepository
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

MAX_EVENTS: Final = 100
# Items with no date are counted up to here.
UNDATED_CAP: Final = 1000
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
    says which connected items count; `connected` adds the dates of those items.
    """

    query: Mapping[str, Any]
    about: uuid.UUID | None = None
    connected: bool = False
    field: ChosenField | None = None


@dataclass(kw_only=True)
class ListTimelineQuery(WhoseDates):
    """Request for a page of dated events, between two dates if given."""

    span: Span = field(default_factory=Span)
    newest_first: bool = False
    after: Cursor | None = None
    limit: int = 50


@dataclass(kw_only=True)
class SummariseTimelineQuery(WhoseDates):
    """Request for how many events each period has."""

    scale: TimelineScale = TimelineScale.YEAR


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
class TimelinePage:
    """Events in order, every item they name, and where the next page starts."""

    events: list[DatedValue]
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
class UndatedPage:
    """Items with no date, and the id to continue after."""

    nodes: list[Node]
    covers: dict[uuid.UUID, str]
    next: uuid.UUID | None


def _date_fields_of(
    on: DateOn, schemas: Mapping[str, Mapping[str, Any]]
) -> Iterator[DateField]:
    """The live date fields of each type, a column of a table included."""
    for slug, schema in schemas.items():
        for key, prop in _live_properties(schema):
            if kind_of(prop) in DATE_KINDS:
                yield DateField(on=on, type=slug, key=key)
            rows = prop.get("items")
            if isinstance(rows, dict):
                for sub_key, column in _live_properties(rows):
                    if kind_of(column) in DATE_KINDS:
                        yield DateField(on=on, type=slug, key=key, sub_key=sub_key)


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

    async def _of(
        self, query: WhoseDates, scope: ContentFilter
    ) -> tuple[TimelineOf, list[QueryWarning]]:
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
        items, _ = type_views(await load_node_types(self._repos, scope))
        connections, _ = type_views(await load_edge_types(self._repos, scope))
        chosen = query.field
        fields = tuple(
            f
            for f in (
                *_date_fields_of(DateOn.ITEM, items),
                *_date_fields_of(DateOn.CONNECTION, connections),
            )
            if chosen is None
            or (f.on, f.key, f.sub_key) == (chosen.on, chosen.key, chosen.sub_key)
        )
        return TimelineOf(
            fields=fields,
            resolved=resolved,
            about=query.about,
            connected=query.connected,
        ), warnings

    async def _shown(
        self, ids: Iterable[uuid.UUID | None], actor: Actor, scope: ContentFilter
    ) -> ShownItems:
        wanted = list({i for i in ids if i is not None})
        if not wanted:
            return ShownItems(nodes={}, covers={})
        nodes = await self._repos.nodes.list(
            scope=scope, after=None, limit=len(wanted), ids=wanted
        )
        covers = (
            await self._item_covers.thumbnails([n.id for n in nodes], actor)
            if self._item_covers is not None
            else {}
        )
        return ShownItems(
            nodes={n.id: n for n in nodes},
            covers={i: cover.url for i, cover in covers.items()},
        )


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
        order = SortOrder.DESC if query.newest_first else SortOrder.ASC
        after = _resume(query.after, order)
        scope = self.scope(actor)
        of, warnings = await self._of(query, scope)
        found = await self._timeline.events(
            of,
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
        logger.debug("timeline listed", events=len(events))
        return TimelinePage(
            events=events,
            items=shown,
            next=_position(events[-1], order) if more else None,
            warnings=warnings,
        )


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
        of, warnings = await self._of(query, scope)
        periods = await self._timeline.counts(of, scope=scope, scale=query.scale)
        undated = await self._timeline.undated(of, scope=scope, limit=UNDATED_CAP + 1)
        return TimelineSummary(
            periods=periods,
            undated=min(len(undated), UNDATED_CAP),
            undated_capped=len(undated) > UNDATED_CAP,
            fields=list(of.fields),
            warnings=warnings,
        )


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
        of, _ = await self._of(query, scope)
        ids = await self._timeline.undated(
            of, scope=scope, limit=query.limit + 1, after=query.after
        )
        page = ids[: query.limit]
        shown = await self._shown(page, actor, scope)
        return UndatedPage(
            nodes=[shown.nodes[i] for i in page if i in shown.nodes],
            covers=shown.covers,
            next=page[-1] if len(ids) > query.limit else None,
        )


def _position(event: DatedValue, order: SortOrder) -> Cursor:
    return Cursor(
        sort=_CURSOR_KEYS,
        order=(order, order),
        values=(event.value, event.place),
        id=event.holder_id,
    )


def _resume(after: Cursor | None, order: SortOrder) -> DatedValue | None:
    """The event a cursor stands for: only what orders it matters."""
    if after is None:
        return None
    if after.sort != _CURSOR_KEYS or after.order != (order, order):
        raise InvalidCursorError("The page cursor is from a different sort or order.")
    match after.values:
        case (str(value), str(place)) if is_date(value):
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
