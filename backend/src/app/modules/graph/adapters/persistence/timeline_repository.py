from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import (
    ARRAY,
    Integer,
    Text,
    and_,
    case,
    cast,
    column,
    func,
    literal,
    null,
    or_,
    select,
    text as text_clause,
    true,
    tuple_,
    union_all,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID, distinct_on
from sqlalchemy.orm import aliased

from app.modules.graph.adapters.persistence.models import EdgeModel, NodeModel
from app.modules.graph.adapters.persistence.query_env import QueryEnv
from app.modules.graph.adapters.persistence.query_sql import compile_where
from app.modules.graph.adapters.persistence.reach_sql import execute_walk
from app.modules.graph.adapters.persistence.search_sql import prepare_for_text
from app.modules.graph.adapters.persistence.timeline_lanes_sql import (
    kept,
    lane_members,
    lanes_by_row,
)
from app.modules.graph.application.schema_meta import NAMESPACE
from app.modules.graph.domain.query import ConnectionCondition, walk_conditions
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
    lanes_in_order,
)
from app.platform.orm_mixins import owned_by
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Callable, Collection, Iterator, Sequence

    from sqlalchemy import (
        CTE,
        ColumnElement,
        CompoundSelect,
        Executable,
        FromClause,
        Result,
        Select,
        SQLColumnExpression,
        TableValuedAlias,
    )
    from sqlalchemy.ext.asyncio import AsyncSession

    # The ends of the connection a date is on, or of the one that joins its item to the
    # timeline's, whose type is then given too.
    type _Joined = tuple[
        SQLColumnExpression[Any], SQLColumnExpression[Any], SQLColumnExpression[Any]
    ]

    from app.modules.graph.domain.timeline import LaneFilter
    from app.modules.graph.ports.external_conditions import ExternalConditions
    from app.modules.graph.ports.timeline_repository import TimelineOf
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

_C = "C"  # byte-wise collation: Python's string order
_PERIOD_LENGTH = {TimelineScale.YEAR: 4, TimelineScale.MONTH: 7}


def _period_of(value: ColumnElement[str], scale: TimelineScale) -> ColumnElement[str]:
    """The start of the period a date is in: `1980` for a decade, `1984-03` a month."""
    if scale is TimelineScale.DECADE:
        return func.left(value, 3) + "0"
    return func.left(value, _PERIOD_LENGTH[scale])


def _order_keys(rows: FromClause) -> tuple[ColumnElement[Any], ...]:
    """What dates are ordered by: `DatedValue.sort_key`."""
    place = (
        rows.c.key
        + "/"
        + rows.c.sub_key
        + ":"
        + func.lpad(cast(rows.c.position, Text), 6, "0")
    ).collate(_C)
    return rows.c.value, rows.c.holder, place


def _live(
    model: type[NodeModel | EdgeModel], scope: ContentFilter
) -> ColumnElement[bool]:
    return and_(model.deleted_at.is_(None), owned_by(model, scope.user_id))


def _field_rows(fields: Sequence[DateField], name: str) -> TableValuedAlias:
    """The date fields as rows, to join what holds them to."""

    def listed(values: list[str]) -> ColumnElement[Any]:
        return cast(values, ARRAY(Text))

    return (
        func.unnest(
            listed([f.type for f in fields]),
            listed([f.key for f in fields]),
            listed([f.sub_key for f in fields]),
        )
        .table_valued("type", "key", "sub_key", name=name)
        .render_derived()
    )


def _labelled(joined: _Joined) -> Iterator[ColumnElement[Any]]:
    names = ("source", "target", "through")
    return (part.label(name) for part, name in zip(joined, names, strict=True))


def _dated(
    holders: Select[Any],
    model: type[NodeModel | EdgeModel],
    fields: Sequence[DateField],
    on: DateOn,
    joined: _Joined,
) -> list[Select[*tuple[Any, ...]]]:
    """Read each date in `fields` from the rows of `holders`.

    A field of its own and a column of a table are read apart: most fields are the
    first, and unpacking an array for each would take several times as long.
    """

    def read(
        wanted: Sequence[DateField], kind: str
    ) -> Iterator[Select[*tuple[Any, ...]]]:
        if not wanted:
            return
        field = _field_rows(wanted, f"{on.value}_{kind}")
        found = holders.join(field, field.c.type == model.type)
        value: ColumnElement[Any] = model.attributes[field.c.key]
        position: ColumnElement[int] = literal(0, Integer)
        if kind == "column":
            # Anything but a table is an empty one, so that a value from before a field
            # was changed cannot fail the read.
            rows = (
                func.jsonb_array_elements(
                    case(
                        (func.jsonb_typeof(value) == "array", value),
                        else_=cast(literal("[]", Text), JSONB),
                    ),
                    type_=JSONB,
                )
                .table_valued(
                    column("held", JSONB), with_ordinality="n", name=f"{on.value}_rows"
                )
                .render_derived()
            )
            found = found.join(rows, literal(True))
            value, position = (
                rows.c.held[field.c.sub_key],
                cast(rows.c.n, Integer),
            )
        text = value.astext.collate(_C)
        yield found.where(
            func.jsonb_typeof(value) == "string",
            text.regexp_match(PARTIAL_DATE_PATTERN),
        ).with_only_columns(
            literal(on.value, Text).label("on"),
            model.id.label("holder"),
            model.type.label("type"),
            field.c.key.label("key"),
            field.c.sub_key.label("sub_key"),
            position.label("position"),
            text.label("value"),
            *_labelled(joined),
            maintain_column_froms=True,
        )

    mine = [f for f in fields if f.on is on]
    return [
        *read([f for f in mine if not f.sub_key], "own"),
        *read([f for f in mine if f.sub_key], "column"),
    ]


def _beyond_type(
    holders: Select[Any], of: TimelineOf, joined: _Joined
) -> Select[*tuple[Any, ...]]:
    """Read each date in the fields that one item has beyond its type's."""
    properties = NodeModel.extra_schema["properties"]
    extra = (
        func.jsonb_each(
            case(
                (func.jsonb_typeof(properties) == "object", properties),
                else_=cast(literal("{}", Text), JSONB),
            )
        )
        .table_valued(column("key", Text), column("value", JSONB), name="extra")
        .render_derived()
    )
    meta = extra.c.value[NAMESPACE]
    value = NodeModel.attributes[extra.c.key]
    text = value.astext.collate(_C)
    item_type = func.coalesce(NodeModel.type, "")
    # One the type has as well is read with the type's.
    typed = [
        (f.type, f.key) for f in of.fields if f.on is DateOn.ITEM and not f.sub_key
    ]
    wanted = [
        NodeModel.extra_schema.is_not(None),
        meta["kind"].astext.in_(sorted(DATE_KINDS)),
        func.coalesce(meta["archived"].astext, "false") != "true",
        func.jsonb_typeof(value) == "string",
        text.regexp_match(PARTIAL_DATE_PATTERN),
    ]
    if typed:
        wanted.append(tuple_(item_type, extra.c.key).not_in(typed))
    if of.extra_keys is not None:
        wanted.append(extra.c.key.in_(sorted(of.extra_keys)))
    return (
        holders.join(extra, literal(True))
        .where(*wanted)
        .with_only_columns(
            literal(DateOn.ITEM.value, Text).label("on"),
            NodeModel.id.label("holder"),
            item_type.label("type"),
            extra.c.key.label("key"),
            literal("", Text).label("sub_key"),
            literal(0, Integer).label("position"),
            text.label("value"),
            *_labelled(joined),
            maintain_column_froms=True,
        )
    )


def _ends(
    scope: ContentFilter,
    undirected: Collection[str],
    wanted: Callable[[SQLColumnExpression[Any]], ColumnElement[bool]],
    without: uuid.UUID | None,
) -> CompoundSelect[*tuple[Any, ...]]:
    """The live connections of the `wanted` items, a row for each end that is one."""

    def read(outgoing: bool) -> Select[*tuple[Any, ...]]:
        source, target = EdgeModel.source_id, EdgeModel.target_id
        item, far = (source, target) if outgoing else (target, source)
        stmt = (
            select(
                item.label("item"),
                EdgeModel.type.label("type"),
                (
                    literal(True)
                    if outgoing
                    else EdgeModel.type.in_(sorted(undirected))
                ).label("outgoing"),
                far.label("far"),
                EdgeModel.id.label("edge"),
            )
            .join(NodeModel, NodeModel.id == far)
            .where(
                _live(EdgeModel, scope),
                _live(NodeModel, scope),
                wanted(item),
            )
        )
        return stmt if without is None else stmt.where(far != without)

    return union_all(read(True), read(False))


class SqlAlchemyTimelineRepository:
    """Postgres-backed `TimelineRepository`, reading dates from the rows that hold them.

    Which strings are dates is for each type to say, so they are not kept in a table of
    their own, as places are: it would have to be made again whenever a type changed.
    """

    def __init__(
        self, session: AsyncSession, external: ExternalConditions | None = None
    ) -> None:
        self._session = session
        self._external = external

    def _filter(
        self, of: TimelineOf, scope: ContentFilter
    ) -> ColumnElement[bool] | None:
        """What the query asks of an item, or `None` for nothing."""
        return compile_where(
            of.resolved, QueryEnv(scope=scope, external=self._external)
        )

    def _matching(self, of: TimelineOf, scope: ContentFilter) -> Select[Any]:
        """The ids of the live items the query matches."""
        stmt = select(NodeModel.id).where(_live(NodeModel, scope))
        where = self._filter(of, scope)
        return stmt if where is None else stmt.where(where)

    def _connections(
        self, of: TimelineOf, scope: ContentFilter, matching: CTE | None
    ) -> Select[Any]:
        """The connections whose dates count.

        The items at both ends are joined by their ids, not looked for in a list of
        them. For a statement run often Postgres settles on a plan that knows nothing
        of its values, and with the list that took most of a minute.
        """
        source, target = EdgeModel.source_id, EdgeModel.target_id
        near, far = aliased(NodeModel), aliased(NodeModel)
        stmt = (
            select(EdgeModel.id)
            .join(near, near.id == source)
            .join(far, far.id == target)
            .where(
                _live(EdgeModel, scope),
                *(
                    and_(end.deleted_at.is_(None), owned_by(end, scope.user_id))
                    for end in (near, far)
                ),
            )
        )

        def among(end: SQLColumnExpression[Any]) -> ColumnElement[bool]:
            return true() if matching is None else end.in_(select(matching.c.id))

        if of.about is None:
            return stmt.where(or_(among(source), among(target)))
        return stmt.where(
            or_(
                and_(source == of.about, among(target)),
                and_(target == of.about, among(source)),
            )
        )

    def _dates(self, of: TimelineOf, scope: ContentFilter) -> CTE | None:
        """Every date the timeline has, or `None` when no field can hold one."""
        items = self._matching(of, scope)
        matching: CTE | None = None
        if self._filter(of, scope) is not None:
            # Worked out once, as a search by text is the slowest part by far.
            matching = items.cte("matching").prefix_with("MATERIALIZED")
            items = select(NodeModel.id).join(matching, matching.c.id == NodeModel.id)
        connections = self._connections(of, scope, matching)
        no_id, no_type = cast(null(), UUID(as_uuid=True)), cast(null(), Text)
        joined: _Joined = (no_id, no_id, no_type)
        on_connections = _dated(
            connections,
            EdgeModel,
            of.fields,
            DateOn.CONNECTION,
            (EdgeModel.source_id, EdgeModel.target_id, no_type),
        )
        if of.about is not None:
            items = select(NodeModel.id).where(_live(NodeModel, scope))
            if of.connected:
                if on_connections:
                    own = union_all(*on_connections).cte("on_connections")
                    on_connections = [select(own)]
                    connections = connections.where(
                        EdgeModel.id.not_in(select(own.c.holder))
                    )
                source, target = EdgeModel.source_id, EdgeModel.target_id
                far = case((source == of.about, target), else_=source)
                # One item may be joined twice; the first connection speaks for it.
                through = (
                    connections.where(source != target)
                    .with_only_columns(
                        far.label("item"),
                        source.label("source"),
                        target.label("target"),
                        EdgeModel.type.label("type"),
                        maintain_column_froms=True,
                    )
                    .ext(distinct_on(far))
                    .order_by(far, EdgeModel.id)
                    .cte("through")
                )
                # From the few there are to the items: the other way reads every item.
                them = union_all(
                    select(literal(of.about).label("item"), *_labelled(joined)),
                    select(
                        through.c.item,
                        *_labelled(
                            (through.c.source, through.c.target, through.c.type)
                        ),
                    ),
                ).cte("them")
                items = items.join(them, them.c.item == NodeModel.id)
                joined = (them.c.source, them.c.target, them.c.through)
            else:
                items = items.where(NodeModel.id == of.about)
        reads = [
            *_dated(items, NodeModel, of.fields, DateOn.ITEM, joined),
            *on_connections,
        ]
        if of.extra_keys is None or of.extra_keys:
            reads.append(_beyond_type(items, of, joined))
        return union_all(*reads).cte("dates") if reads else None

    async def _run(self, stmt: Executable, of: TimelineOf) -> Result[Any]:
        """Execute, planned for its values each time, as they are far from alike.

        A query that follows several hops runs under the walk time limit.
        """
        await prepare_for_text(self._session)
        await self._session.execute(
            text_clause("SET LOCAL plan_cache_mode = force_custom_plan")
        )
        if any(
            isinstance(condition, ConnectionCondition) and condition.depth > 1
            for _, condition in walk_conditions(of.resolved.query.where)
        ):
            return await execute_walk(self._session, stmt)
        return await self._session.execute(stmt)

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
        logger.debug("reading a timeline", fields=len(of.fields), limit=limit)
        dates = self._dates(of, scope)
        if dates is None:
            return []
        stmt = select(dates)
        value = dates.c.value
        if span.start is not None:
            # A year or a month counts as its first day.
            first_day = value + func.substr("-01-01", func.length(value) - 3)
            stmt = stmt.where(first_day.collate(_C) >= span.start)
        if span.end is not None:
            stmt = stmt.where(func.left(value, len(span.end)).collate(_C) <= span.end)
        if after is not None:
            row, last = tuple_(*_order_keys(dates)), tuple_(*after.sort_key)
            stmt = stmt.where(row < last if newest_first else row > last)

        def in_order(rows: Select[Any], of_rows: FromClause) -> Select[Any]:
            keys = _order_keys(of_rows)
            return rows.order_by(
                *(key.desc() if newest_first else key.asc() for key in keys)
            ).limit(limit)

        lanes = of.lanes
        if lanes is None:
            stmt = in_order(stmt, dates)
        else:
            rows: FromClause = dates
            if of.keep is not None:
                # Kept to some lanes, every date's are asked about first.
                numbered = stmt.add_columns(func.row_number().over().label("rid"))
                rows = numbered.cte("numbered")
                keeping = kept(rows, lanes, scope, of.keep).subquery("kept")
                stmt = select(rows).join(keeping, keeping.c.rid == rows.c.rid)
            page = (
                in_order(stmt, rows)
                .add_columns(func.row_number().over().label("page_rid"))
                .cte("page")
            )
            by_row = lanes_by_row(
                page.alias("page_rows"), lanes, scope, rid="page_rid"
            ).subquery("lanes")
            stmt = in_order(
                select(page, by_row.c.lanes).outerjoin(
                    by_row, by_row.c.rid == page.c.page_rid
                ),
                page,
            )
        return [
            DatedValue(
                value=r.value,
                holder_id=r.holder,
                field=DateField(
                    on=DateOn(r.on), type=r.type, key=r.key, sub_key=r.sub_key
                ),
                position=r.position,
                source_id=r.source,
                target_id=r.target,
                through=r.through,
                lanes=()
                if lanes is None
                else lanes_in_order(
                    Lane(key=key, label=label) for key, label in r.lanes or ()
                ),
            )
            for r in await self._run(stmt, of)
        ]

    def _numbered(self, of: TimelineOf, scope: ContentFilter) -> CTE | None:
        """The dates, numbered (`rid`), when there are lanes to read."""
        dates = self._dates(of, scope)
        if dates is None or of.lanes is None:
            return None
        return (
            select(dates)
            .add_columns(func.row_number().over().label("rid"))
            .cte("numbered")
        )

    async def counts(
        self, of: TimelineOf, *, scope: ContentFilter, scale: TimelineScale
    ) -> builtins.list[PeriodCount]:
        """Return how many dates each period with any has, the earliest first."""
        dates: FromClause | None = self._dates(of, scope)
        if dates is None:
            return []
        value = dates.c.value
        if of.keep is not None and of.lanes is not None:
            rows = self._numbered(of, scope)
            assert rows is not None
            keeping = kept(rows, of.lanes, scope, of.keep).subquery("kept")
            value = rows.c.value
            dates = rows.join(keeping, keeping.c.rid == rows.c.rid)
        start = _period_of(value, scale)
        periods = select(start.collate(_C).label("start")).select_from(dates).subquery()
        stmt = (
            select(periods.c.start, func.count().label("found"))
            .group_by(periods.c.start)
            .order_by(periods.c.start)
        )
        return [
            PeriodCount(start=r.start, count=r.found) for r in await self._run(stmt, of)
        ]

    async def band_counts(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        scale: TimelineScale,
        bands: Sequence[LaneFilter],
    ) -> builtins.list[builtins.list[PeriodCount]]:
        """Return the periods of the events each of `bands` keeps, in the same order.

        One query: the lanes' members are worked out once, for every band.
        """
        found: builtins.list[builtins.list[PeriodCount]] = [[] for _ in bands]
        rows = self._numbered(of, scope)
        if rows is None or not bands:
            return found
        assert of.lanes is not None
        members = lane_members(rows, of.lanes, scope).cte("band_members")
        each = []
        for n, band in enumerate(bands):
            keeping = kept(rows, of.lanes, scope, band, members).subquery(f"band_{n}")
            each.append(select(literal(n).label("band"), keeping.c.rid))
        banded = union_all(*each).subquery("banded")
        start = _period_of(rows.c.value, scale).collate(_C).label("start")
        stmt = (
            select(banded.c.band, start, func.count().label("found"))
            .select_from(banded.join(rows, rows.c.rid == banded.c.rid))
            .group_by(banded.c.band, start)
            .order_by(banded.c.band, start)
        )
        for r in await self._run(stmt, of):
            found[r.band].append(PeriodCount(start=r.start, count=r.found))
        return found

    async def lanes(
        self, of: TimelineOf, *, scope: ContentFilter
    ) -> builtins.list[LaneCount]:
        """Return each lane with any events, with how many and its first and last."""
        numbered = self._numbered(of, scope)
        if numbered is None:
            return []
        rows = numbered
        assert of.lanes is not None
        members = lane_members(rows, of.lanes, scope).subquery("lane_members")
        named = (
            select(
                members.c.gkey,
                func.min(members.c.glabel).label("glabel"),
                func.count(members.c.rid.distinct()).label("found"),
                func.min(rows.c.value.collate(_C)).label("first"),
                func.max(rows.c.value.collate(_C)).label("last"),
            )
            .join(rows, rows.c.rid == members.c.rid)
            .group_by(members.c.gkey)
        )
        laned = select(members.c.rid)
        none = select(
            cast(null(), Text).label("gkey"),
            cast(null(), Text).label("glabel"),
            func.count().label("found"),
            func.min(rows.c.value.collate(_C)).label("first"),
            func.max(rows.c.value.collate(_C)).label("last"),
        ).where(rows.c.rid.not_in(laned))
        return [
            LaneCount(
                lane=Lane(key=r.gkey, label=r.glabel),
                count=r.found,
                first=r.first,
                last=r.last,
            )
            for r in await self._run(union_all(named, none), of)
            if r.found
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
        dates, stmt = self._dates(of, scope), self._matching(of, scope)
        if dates is not None:
            dated = union_all(
                select(dates.c.holder).where(dates.c.on == DateOn.ITEM.value),
                select(dates.c.source).where(dates.c.source.is_not(None)),
                select(dates.c.target).where(dates.c.target.is_not(None)),
            ).cte("dated")
            stmt = stmt.outerjoin(dated, dated.c.holder == NodeModel.id).where(
                dated.c.holder.is_(None)
            )
        if after is not None:
            stmt = stmt.where(NodeModel.id > after)
        stmt = stmt.order_by(NodeModel.id).limit(limit)
        return list((await self._run(stmt, of)).scalars())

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
        ids = list(item_ids)
        ends = _ends(scope, undirected, lambda item: item.in_(ids), without).subquery()
        way = (ends.c.item, ends.c.type, ends.c.outgoing)
        # An item joined twice in one way counts once, from when it first was.
        once = select(ends).ext(distinct_on(*way, ends.c.far))
        if kinds is not None:
            once = once.where(
                tuple_(ends.c.type, ends.c.outgoing).in_(
                    [(kind.type, kind.outgoing) for kind in kinds]
                )
            )
        first = once.order_by(*way, ends.c.far, ends.c.edge).subquery()
        of_kind = (first.c.item, first.c.type, first.c.outgoing)
        ranked = select(
            first,
            func.row_number()
            .over(partition_by=of_kind, order_by=first.c.edge)
            .label("place"),
            func.count().over(partition_by=of_kind).label("total"),
        ).subquery()
        stmt = (
            select(ranked)
            .where(ranked.c.place <= each)
            .order_by(ranked.c.item, ranked.c.type, ranked.c.outgoing, ranked.c.place)
        )
        found: dict[
            tuple[uuid.UUID, ConnectionKind], tuple[int, builtins.list[uuid.UUID]]
        ] = {}
        for r in await self._session.execute(stmt):
            kind = ConnectionKind(type=r.type, outgoing=r.outgoing)
            found.setdefault((r.item, kind), (r.total, []))[1].append(r.far)
        return [
            JoinedItems(item_id=item, kind=kind, joined=tuple(far), total=total)
            for (item, kind), (total, far) in found.items()
        ]

    async def kinds(
        self,
        of: TimelineOf,
        *,
        scope: ContentFilter,
        undirected: Collection[str] = (),
    ) -> builtins.list[ConnectionKind]:
        """Return the kinds of connection the timeline's items have."""
        dates = self._dates(of, scope)
        if dates is None:
            return []
        dated = select(dates.c.holder).where(dates.c.on == DateOn.ITEM.value)
        if of.about is not None:
            dated = dated.where(dates.c.holder != of.about)
        ends = _ends(
            scope, undirected, lambda item: item.in_(dated), of.about
        ).subquery()
        stmt = select(ends.c.type, ends.c.outgoing).distinct()
        return [
            ConnectionKind(type=r.type, outgoing=r.outgoing)
            for r in await self._run(stmt, of)
        ]
