"""Evaluate aggregate measures in SQL.

The twin of `aggregate_eval`: the same items give the same answers, to the same
number of decimal places. A measure becomes one `SELECT` over the items the query
matches; the caller adds the scope and the query's own `WHERE`. A value is read
from the item's details the way a search reads a field, and an item whose field is
empty or of another shape is left out of that measure.
"""

from datetime import date  # noqa: TC003
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Numeric,
    Select,
    String,
    and_,
    case,
    cast,
    distinct,
    false,
    func,
    literal,
    literal_column,
    null as sql_null,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.elements import ColumnElement

from app.modules.graph.adapters.persistence.computed_sql import computed_json
from app.modules.graph.adapters.persistence.models import EdgeModel, NodeModel
from app.modules.graph.adapters.persistence.query_sql import (
    _C,
    _FLOAT_MAX,
    _NUMERIC,
    _str,
    _typed,
    related_filters,
)
from app.modules.graph.adapters.persistence.related_sql import related_sql
from app.modules.graph.domain.aggregate import (
    MONEY,
    CurrencyValue,
    GroupValue,
    Measure,
    MeasureSource,
    MeasureValue,
    ResolvedGroup,
    ResolvedMeasure,
    tidy,
)
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

    from app.shared_kernel.content_filter import ContentFilter

type _Expr = ColumnElement[Any]


def _numeric(j: _Expr) -> _Expr:
    """A JSON number as an exact numeric, or NULL when it is not one a float holds."""
    in_range = func.abs(cast(j, Numeric)) <= literal(_FLOAT_MAX, Numeric)
    # Nested CASEs: the numeric cast must only see JSON numbers.
    return _typed(j, "number", case((in_range, cast(j, Numeric)), else_=sql_null()))


type _Subject = type[NodeModel] | type[EdgeModel]


type _Stored = Callable[[MeasureSource], _Expr]


def _stored(subject: _Subject) -> _Stored:
    """A source's JSON as the item or connection stores it."""
    return lambda source: subject.attributes[source.key]


def _worked_out(
    measure: ResolvedMeasure, today: date | None, scope: ContentFilter | None
) -> _Stored:
    """A source's JSON, worked out when its field is computed and stored otherwise.

    The computed value is the JSON a stored one of that kind has, so everything
    after reads it as it reads a stored field.
    """

    def read(source: MeasureSource) -> _Expr:
        fields = measure.computed.get(source.types[0])
        if fields is None or source.key not in fields.computed:
            return NodeModel.attributes[source.key]
        assert today is not None
        return computed_json(
            fields,
            source.key,
            today=today,
            related=related_sql(
                measure.relationships,
                scope,
                related_filters(measure.related_wheres, scope),
            ),
        )

    return read


def _currency(json: _Stored) -> Callable[[MeasureSource], _Expr]:
    def read(source: MeasureSource) -> _Expr:
        return _str(json(source)["currency"])

    return read


def _value(kind: str, fn: str, json: _Stored) -> Callable[[MeasureSource], _Expr]:
    """What one source reads, for a field of this kind, on an item or a connection."""
    currency = _currency(json)

    def read(source: MeasureSource) -> _Expr:
        j = json(source)
        if kind in _NUMERIC:
            return _numeric(j)
        if kind == MONEY:
            # An amount with no currency is no amount, as in memory.
            return case(
                (currency(source).is_not(None), _numeric(j["value"])),
                else_=sql_null(),
            )
        if kind == "boolean":
            return _typed(j, "boolean", cast(j, Boolean))
        if kind == "location":
            if fn == "distinct":
                return _str(j["country"])
            point = and_(
                func.jsonb_typeof(j["lat"]) == "number",
                func.jsonb_typeof(j["lon"]) == "number",
            )
            return case((point, literal("")), else_=sql_null())
        return _str(j)

    return read


def _by_type(
    measure: ResolvedMeasure,
    read: Callable[[MeasureSource], _Expr],
    subject: _Subject = NodeModel,
) -> _Expr:
    """The expression that reads each item through the source for its type."""
    return case(
        *((subject.type.in_(source.types), read(source)) for source in measure.sources),
        else_=sql_null(),
    )


def _function(
    measure: ResolvedMeasure, expr: _Expr, subject: _Subject = NodeModel
) -> _Expr:
    fn = measure.measure.fn
    if fn == "count":
        return func.count(expr)
    if fn == "missing":
        types = [slug for source in measure.sources for slug in source.types]
        return func.count().filter(subject.type.in_(types)) - func.count(expr)
    if fn == "distinct":
        return func.count(distinct(expr))
    if fn == "sum":
        return func.sum(expr)
    if fn == "avg":
        return func.avg(expr)
    ordered = expr if measure.kind in _NUMERIC | {MONEY} else expr.collate(_C)
    return func.min(ordered) if fn == "min" else func.max(ordered)


# What a grouped count of items is measured with.
ITEMS = ResolvedMeasure(measure=Measure(fn="count"), kind=None, sources=())
# What a grouped count is measured with when the groups are connection types.
CONNECTIONS = ResolvedMeasure(
    measure=Measure(fn="count", on="connections"), kind=None, sources=()
)

# The keys of an item that belongs to no group: one NULL.
_UNSET = literal_column("'[null]'::jsonb", JSONB)
# The string elements of a JSON array; strict, so a nested array is not unwrapped.
_TEXT_ELEMENTS: _Expr = literal_column("""'strict $[*] ? (@.type() == "string")'""")


def _group_keys(group: ResolvedGroup) -> _Expr:
    """A JSON array of the keys of the groups an item is in, `[null]` for none."""
    if group.group.by == "type":
        return func.jsonb_build_array(NodeModel.type, type_=JSONB)
    if group.group.by == "tag":
        return case(
            (func.jsonb_array_length(NodeModel.tags) == 0, _UNSET), else_=NodeModel.tags
        )
    reads = []
    for source in group.sources:
        j = NodeModel.attributes[source.key]
        if group.group.part:
            j = j[group.group.part]
        json_type = func.jsonb_typeof(j)
        if group.kind == "multichoice":
            # Only the text choices name a group, as in memory.
            texts = func.jsonb_path_query_array(j, _TEXT_ELEMENTS, type_=JSONB)
            held = and_(json_type == "array", func.jsonb_array_length(texts) > 0)
            reads.append(
                (NodeModel.type.in_(source.types), case((held, texts), else_=_UNSET))
            )
            continue
        named = "boolean" if group.kind == "boolean" else "string"
        # A location's group is named by one part of it, which is text.
        reads.append(
            (
                NodeModel.type.in_(source.types),
                case(
                    (json_type == named, func.jsonb_build_array(j, type_=JSONB)),
                    else_=_UNSET,
                ),
            )
        )
    return case(*reads, else_=_UNSET)


def _related_rows(group: ResolvedGroup, scope: ContentFilter) -> Any:  # noqa: ANN401
    """A lateral select of the distinct live items connected to the outer item.

    Read the way a `connection` condition reads it: a live edge of the named
    relationship at the end `direction` asks for (either end for `any`, or for a
    relationship with no direction), to a live item in `scope`.
    """
    chosen, info = group.group, group.related
    assert info is not None
    assert chosen.direction is not None
    far = NodeModel.__table__.alias()
    out_ok: _Expr = and_(
        EdgeModel.source_id == NodeModel.id,
        EdgeModel.type.in_(info.ends_at("out", chosen.direction)),
    )
    in_ok: _Expr = and_(
        EdgeModel.target_id == NodeModel.id,
        EdgeModel.type.in_(info.ends_at("in", chosen.direction)),
    )
    far_id: _Expr = case((out_ok, EdgeModel.target_id), else_=EdgeModel.source_id)
    return (
        select(cast(far.c.id, String).label("gkey"), far.c.name.label("glabel"))
        .select_from(EdgeModel)
        .join(far, far.c.id == far_id)
        .where(
            or_(out_ok, in_ok),
            or_(
                EdgeModel.source_id == NodeModel.id,
                EdgeModel.target_id == NodeModel.id,
            ),
            EdgeModel.deleted_at.is_(None),
            owned_by(EdgeModel, scope.user_id),
            far.c.deleted_at.is_(None),
            true() if scope.user_id is None else far.c.owner_id == scope.user_id,
        )
        .distinct()
        .lateral("g")
    )


def _group_rows(group: ResolvedGroup, scope: ContentFilter | None) -> Any:  # noqa: ANN401
    """A lateral join: one row per distinct key of each item, with the key as `gkey`."""
    if group.group.by == "related":
        assert scope is not None
        return _related_rows(group, scope)
    key = func.jsonb_array_elements_text(_group_keys(group)).column_valued("gkey")
    return select(key).distinct().lateral("g")


def statement(
    measure: ResolvedMeasure,
    group: ResolvedGroup | None = None,
    *,
    scope: ContentFilter | None = None,
    today: date | None = None,
) -> Select[Any]:
    """The `SELECT` for one measure, to which the caller adds scope and filter.

    `today` is the date a computed field is worked out for; a measure of one needs it.

    A money measure also selects its currency and groups by it, so currencies are
    never mixed. With a `group`, each row leads with the key of a group and an item
    is counted in every group it is in; the count of items also gives the group's
    label (the name of a related item), and `scope` is needed for a related group.
    """
    lead: list[_Expr] = []
    rows = None
    if group is not None:
        rows = _group_rows(group, scope)
        lead = [rows.c.gkey]

    def build(*columns: _Expr) -> Select[Any]:
        stmt = select(*lead, *columns).select_from(NodeModel)
        if rows is None:
            return stmt
        # A related item may not exist: the item is then in the unset group.
        joined = stmt.outerjoin if group and group.group.by == "related" else stmt.join
        return joined(rows, true()).group_by(*lead)

    if not measure.sources:
        if rows is None:
            return build(func.count())
        label = (
            func.min(rows.c.glabel)
            if group and group.group.by == "related"
            else sql_null()
        )
        return build(label, func.count())
    json = _worked_out(measure, today, scope)
    value = _by_type(measure, _value(measure.kind or "", measure.measure.fn, json))
    if not measure.per_currency:
        return build(_function(measure, value))
    currency = _by_type(measure, _currency(json))
    return (
        build(currency, _function(measure, value))
        .where(currency.is_not(None), value.is_not(None))
        .group_by(currency)
        .order_by(currency.collate(_C))
    )


# The connection a grouped total of connections is built on, so the caller's filters and
# `connection_pairs` name the same table.
PAIR_EDGE = EdgeModel.__table__.alias("pair_edge")


def connection_pairs(
    group: ResolvedGroup,
    scope: ContentFilter,
    conditions: Sequence[ColumnElement[bool]],
) -> Any:  # noqa: ANN401
    """Each connection with the key of every group of an item at one of its ends.

    A connection is in a group when an item at either end is, and once however many
    of its ends are. Grouped by connection type it is in the one group of its type.
    `conditions` hold the item and connection filters, which the caller builds over
    the item (`NodeModel`) and the connection (`edge`).
    """
    edge = PAIR_EDGE
    by_type = group.group.by == "connection"
    rows = None if by_type else _group_rows(group, scope)
    key = edge.c.type if rows is None else rows.c.gkey
    joined = (
        select(edge.c.id.label("eid"), key.label("gkey"))
        .select_from(NodeModel)
        .join(
            edge,
            or_(edge.c.source_id == NodeModel.id, edge.c.target_id == NodeModel.id),
        )
    )
    if rows is not None:
        # A related item may not exist: the connection is then in the unset group.
        joined = (
            joined.outerjoin(rows, true())
            if group.group.by == "related"
            else joined.join(rows, true())
        )
    return joined.where(*conditions).distinct().subquery("pairs")


def connection_statement(measure: ResolvedMeasure, pairs: Any = None) -> Select[Any]:  # noqa: ANN401
    """The `SELECT` for one measure over connections, to which the caller adds a filter.

    The twin of `statement` reading the connection's own fields: `type` is the
    connection's type and the value comes from its attributes. A count with no
    field counts the connections. With `pairs` (see `connection_pairs`) each row
    leads with the key of a group, and a connection counts in each group it is in.
    """
    lead = [] if pairs is None else [pairs.c.gkey]

    def build(*columns: _Expr) -> Select[Any]:
        stmt = select(*lead, *columns).select_from(EdgeModel)
        if pairs is None:
            return stmt
        return stmt.join(pairs, pairs.c.eid == EdgeModel.id).group_by(*lead)

    if not measure.sources:
        return build(func.count())
    value = _by_type(
        measure,
        _value(measure.kind or "", measure.measure.fn, _stored(EdgeModel)),
        EdgeModel,
    )
    if not measure.per_currency:
        return build(_function(measure, value, EdgeModel))
    currency = _by_type(measure, _currency(_stored(EdgeModel)), EdgeModel)
    return (
        build(currency, _function(measure, value, EdgeModel))
        .where(currency.is_not(None), value.is_not(None))
        .group_by(currency)
        .order_by(currency.collate(_C))
    )


def outside(
    group: ResolvedGroup, shown: Collection[str | None], scope: ContentFilter
) -> Select[Any]:
    """The ids of the items in a group that is not among the `shown` keys."""
    rows = _group_rows(group, scope)
    named = [key for key in shown if key is not None]
    hidden = or_(
        and_(rows.c.gkey.is_(None), true() if None not in shown else false()),
        and_(rows.c.gkey.is_not(None), rows.c.gkey.not_in(named)),
    )
    stmt = select(NodeModel.id).select_from(NodeModel)
    if group.group.by == "related":
        return stmt.outerjoin(rows, true()).where(hidden)
    return stmt.join(rows, true()).where(hidden)


def _answer(measure: ResolvedMeasure, raw: object) -> float | int | str | None:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        if measure.measure.fn in {"sum", "avg"}:
            return tidy(raw)
        return float(raw)
    return raw if isinstance(raw, int | str) else None


def read(measure: ResolvedMeasure, rows: Sequence[Any]) -> MeasureValue:
    """The measure's value from the rows its statement returned."""
    if measure.per_currency:
        return MeasureValue(
            currencies=tuple(
                CurrencyValue(
                    currency=str(row[0]), value=float(_answer(measure, row[1]) or 0)
                )
                for row in rows
            )
        )
    return MeasureValue(value=_answer(measure, rows[0][0]))


def read_groups(
    measure: ResolvedMeasure, rows: Sequence[Any]
) -> dict[str | None, MeasureValue]:
    """The measure's value in each group from the rows its grouped statement gave."""
    if not measure.per_currency:
        # A count of items also selects the group's label, before the count.
        return {row[0]: MeasureValue(value=_answer(measure, row[-1])) for row in rows}
    found: dict[str | None, list[CurrencyValue]] = {}
    for key, currency, raw in rows:
        found.setdefault(key, []).append(
            CurrencyValue(
                currency=str(currency), value=float(_answer(measure, raw) or 0)
            )
        )
    return {key: MeasureValue(currencies=tuple(v)) for key, v in found.items()}


def group_values(
    counts: Sequence[Any], answers: Sequence[dict[str | None, MeasureValue]]
) -> list[GroupValue]:
    """Every group's size and its value for each measure, from per-group answers."""
    return [
        GroupValue(
            key=key,
            label=label,
            count=size,
            values=tuple(a.get(key, MeasureValue()) for a in answers),
        )
        for key, label, size in counts
    ]
