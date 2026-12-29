"""Compile a query tree to SQLAlchemy.

`query_eval.py` is the reference: every scenario in `test_node_search.py` must
give the same answer here. Three rules keep it honest:

* every leaf is never NULL (COALESCE(..., false) where it could be), so NOT
  never sees SQL NULL;
* every cast sits inside a CASE on `jsonb_typeof`, so a value of the wrong JSON
  type yields NULL instead of an error;
* text that Python compares by code point is compared with COLLATE "C".
"""

import json
import math
import operator
import sys
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final, Literal, cast as type_cast

from sqlalchemy import (
    Boolean,
    Float,
    Numeric,
    String,
    Text,
    and_,
    case,
    cast,
    column,
    exists,
    false,
    func,
    literal,
    literal_column,
    not_,
    null,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.util import ClauseAdapter
from sqlalchemy.types import UserDefinedType

from app.modules.graph.adapters.persistence.computed_sql import computed_json
from app.modules.graph.adapters.persistence.models import (
    EdgeModel,
    EdgePointModel,
    NodeFavouriteModel,
    NodeModel,
    NodePointModel,
)
from app.modules.graph.adapters.persistence.query_env import QueryEnv
from app.modules.graph.adapters.persistence.reach_sql import walk
from app.modules.graph.adapters.persistence.related_sql import related_sql
from app.modules.graph.adapters.persistence.search_sql import (
    has_matching_value,
    like_pattern,
    relevance_expression,
    search_clause,
    unaccent_ilike,
)
from app.modules.graph.domain.location import (
    EARTH_RADIUS_M,
    EDGE_SLACK,
    AreaRef,
    Box,
    box_of,
)
from app.modules.graph.domain.query import (
    COMPLEMENT_OPERATORS,
    CollectionCondition,
    Condition,
    ConnectionCondition,
    Cursor,
    DateCondition,
    DescriptionCondition,
    EveryManualTarget,
    FavouriteCondition,
    FieldCondition,
    FieldReference,
    Group,
    ManualTarget,
    MediaCondition,
    Money,
    NameCondition,
    Operand,
    RelativeDate,
    RequiredCondition,
    ResolvedQuery,
    SmartTarget,
    SortKey,
    SourceLinkCondition,
    SourcePictureCondition,
    StaleTarget,
    TagCondition,
    TextCondition,
    TypeCondition,
    edge_family,
)
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Mapping

    from sqlalchemy import SQLColumnExpression
    from sqlalchemy.orm import InstrumentedAttribute
    from sqlalchemy.sql.selectable import FromClause, TableValuedAlias

    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.location import NearPoint
    from app.modules.graph.domain.reach import ReachDirection
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.outline import Outline, Ring

type _Expr = ColumnElement[Any]
type _Attributes = InstrumentedAttribute[dict[str, Any]]
type _Bool = ColumnElement[bool]

_NUMERIC: Final = frozenset({"number", "duration", "rating"})
_TEXTUAL: Final = frozenset({"text", "url", "email", "phone", "longtext"})
_C: Final = "C"  # byte-wise collation: Python's code-point string order
# Description counts as blank when only ASCII whitespace (see `description_blank`).
_BLANK_PATTERN: Final = r"^[ \t\n\r\f\v]*$"
_FLOAT_MAX: Final = Decimal(int(sys.float_info.max))


def favourite_clause(user_id: uuid.UUID | None, value: bool) -> _Bool:
    """Whether the item is (or is not) a favourite of `user_id`.

    No user, as for a system job, means nobody has favourited anything.
    """
    if user_id is None:
        return not_(true()) if value else true()
    favourited = exists().where(
        NodeFavouriteModel.node_id == NodeModel.id,
        NodeFavouriteModel.user_id == user_id,
    )
    return favourited if value else not_(favourited)


def _never_null(expression: _Bool) -> _Bool:
    return func.coalesce(expression, false())


def _typed(j: _Expr, json_type: str, value: _Expr) -> _Expr:
    """`value` when `j` holds that JSON type, else NULL."""
    return case((func.jsonb_typeof(j) == json_type, value), else_=null())


def _num(j: _Expr) -> _Expr:
    """A JSON number as float8, or NULL when it is not one or too large for one."""
    in_range = func.abs(cast(j, Numeric)) <= literal(_FLOAT_MAX, Numeric)
    # Nested CASEs: the numeric cast must only see JSON numbers.
    return _typed(j, "number", case((in_range, cast(j, Float)), else_=null()))


def _str(j: _Expr) -> _Expr:
    return _typed(j, "string", j.op("#>>", return_type=Text)(literal_column("'{}'")))


def _folded(expression: SQLColumnExpression[Any]) -> _Expr:
    return func.lower(func.immutable_unaccent(expression))


def _json(value: object) -> _Expr:
    return cast(literal(json.dumps(value)), JSONB)


def _array_or_empty(j: _Expr) -> _Expr:
    return case((func.jsonb_typeof(j) == "array", j), else_=_json([]))


def _rows(j: _Expr, name: str) -> TableValuedAlias:
    """The elements of `j` as a table, or no rows when it is not an array."""
    return func.jsonb_array_elements(_array_or_empty(j)).table_valued(
        column("value", JSONB), name=name
    )


def _any_row(rows: TableValuedAlias, *where: _Bool) -> _Bool:
    return exists(select(literal(1)).select_from(rows).where(*where))


def _is_empty(j: _Expr) -> _Bool:
    """Missing, JSON null, "" or []: never NULL itself."""
    return or_(
        j.is_(None),
        func.jsonb_typeof(j) == "null",
        j == _json(""),
        j == _json([]),
    )


_COMPARISONS: Final = {
    "=": operator.eq,
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
}


def _cmp(op: str, left: _Expr, right: Any) -> _Bool:  # noqa: ANN401
    result: _Bool = _COMPARISONS[op](left, right)
    return result


def _ordered(op: str, value: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    if op == "between":
        return and_(value >= operand[0], value <= operand[1])
    return _cmp(op, value, operand)


def _operand(
    operand: Operand,
    kind: str,
    ctx: ResolvedQuery,
    attributes: _Attributes = NodeModel.attributes,
) -> Any:  # noqa: ANN401
    """A bind value, or a column expression for a field reference."""
    if isinstance(operand, tuple):
        return [_operand(item, kind, ctx, attributes) for item in operand]
    if isinstance(operand, RelativeDate):
        return operand.resolve(ctx.today).isoformat()
    if isinstance(operand, FieldReference):
        other = attributes[operand.key]
        if kind == "money":
            return other
        return _str(other) if kind == "date" else _num(other)
    return operand


def _test_numeric(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    return _ordered(op, _num(j), operand)


def _money_parts(operand: Any) -> tuple[Any, Any]:  # noqa: ANN401
    """Amount and currency of a `Money` or of a referenced money field."""
    if isinstance(operand, Money):
        return operand.value, operand.currency
    return _num(operand["value"]), _str(operand["currency"])


def _test_money(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    amount = _num(j["value"])
    currency = _str(j["currency"])
    if op == "between":
        (low, low_currency), (high, high_currency) = map(_money_parts, operand)
        return and_(
            currency == low_currency,
            currency == high_currency,
            amount >= low,
            amount <= high,
        )
    value, value_currency = _money_parts(operand)
    return and_(currency == value_currency, _cmp(op, amount, value))


def _test_date(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    return _ordered(op, _str(j).collate(_C), operand)


def _test_partial_date(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    """Compare only as many characters as the operand gives (year, month, day)."""
    text = _str(j)

    def prefix(bound: str) -> _Expr:
        return func.left(text, len(bound)).collate(_C)

    if op == "between":
        low, high = operand
        return and_(prefix(low) >= low, prefix(high) <= high)
    return _cmp(op, prefix(operand), operand)


def _test_text(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    text = _str(j)
    if op == "~":
        return unaccent_ilike(text, like_pattern(operand))
    items = operand if op == "in" else [operand]
    return _folded(text).in_([_folded(literal(item)) for item in items])


def _test_choice(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    return _str(j).in_(operand if op == "in" else [operand])


def _test_boolean(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    del op
    return j == _json(operand)


def _test_multichoice(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    del op
    return and_(func.jsonb_typeof(j) == "array", j.contains(_json(list(operand))))


def _test_checklist(op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    del operand
    steps = _rows(j, "step")
    step = steps.c.value
    is_object = func.jsonb_typeof(step) == "object"
    open_step = _any_row(steps, is_object, not_(step.contains(_json({"done": True}))))
    if op == "incomplete":
        return open_step
    return and_(_any_row(steps, is_object), not_(open_step))


_TESTS: Final[Mapping[str, Callable[[str, _Expr, Any], _Bool]]] = {
    **dict.fromkeys(_NUMERIC, _test_numeric),
    **dict.fromkeys(_TEXTUAL, _test_text),
    "money": _test_money,
    "date": _test_date,
    "partialdate": _test_partial_date,
    "choice": _test_choice,
    "boolean": _test_boolean,
    "multichoice": _test_multichoice,
    "checklist": _test_checklist,
}


def _test_value(kind: str, op: str, j: _Expr, operand: Any) -> _Bool:  # noqa: ANN401
    """Whether the JSON value `j` satisfies `op`; may be NULL."""
    if op == "empty":
        return _is_empty(j)
    if op == "not_empty":
        return not_(_is_empty(j))
    return _TESTS[kind](op, j, operand)


def _containment(
    kind: str,
    op: str,
    key: str,
    operand: Any,  # noqa: ANN401
    attributes: _Attributes,
) -> _Bool | None:
    """The `attributes @> ...` form of a test, which the GIN index serves.

    Containment on the non-null `attributes` column is never NULL, so it needs
    no COALESCE (which would hide it from the index).
    """
    if op == "=" and kind in {"choice", "boolean"}:
        return attributes.contains({key: operand})
    if op == "has" and kind == "multichoice":
        return attributes.contains({key: list(operand)})
    return None


def _column_test(
    condition: FieldCondition,
    kind: str,
    op: str,
    operand: Any,  # noqa: ANN401
    attributes: _Attributes,
) -> _Bool:
    """A table column: some row matches; `empty` is "no row is filled"."""
    rows = _rows(attributes[condition.key], "row")
    cell = rows.c.value[condition.sub_key]
    if op in {"empty", "not_empty"}:
        filled = _any_row(rows, not_(_is_empty(cell)))
        return filled if op == "not_empty" else not_(filled)
    return _any_row(rows, _test_value(kind, op, cell, operand))


def _metres(
    lat: SQLColumnExpression[float],
    lon: SQLColumnExpression[float],
    from_lat: float,
    from_lon: float,
) -> ColumnElement[float]:
    """The haversine rule of `domain.location.distance_m`, in the same order."""
    half_phi = func.sin(func.radians(lat - from_lat) / 2)
    half_lambda = func.sin(func.radians(lon - from_lon) / 2)
    a = func.power(half_phi, 2) + (
        func.cos(func.radians(from_lat))
        * func.cos(func.radians(lat))
        * func.power(half_lambda, 2)
    )
    return type_cast(
        "ColumnElement[float]",
        2 * EARTH_RADIUS_M * func.asin(func.least(1.0, func.sqrt(a))),
    )


class _Polygon(UserDefinedType[str]):
    """PostgreSQL's own flat polygon, which needs no extension."""

    cache_ok = True

    def get_col_spec(self, **_: object) -> str:
        return "POLYGON"


def _in_outline(
    lat: InstrumentedAttribute[float],
    lon: InstrumentedAttribute[float],
    outline: Outline,
) -> list[_Bool]:
    """Inside the box round the outline, and in one of its polygons but no hole."""
    box = box_of(outline)
    point = func.point(lon, lat)

    def covers(ring: Ring) -> _Bool:
        corners = "(" + ",".join(f"({x!r},{y!r})" for x, y in ring) + ")"
        shape = cast(literal(corners, String), _Polygon())
        return shape.op("@>", return_type=Boolean)(point)

    return [
        lat >= box.south - EDGE_SLACK,
        lat <= box.north + EDGE_SLACK,
        lon >= box.west - EDGE_SLACK,
        lon <= box.east + EDGE_SLACK,
        or_(
            *(
                and_(covers(edge), *(not_(covers(hole)) for hole in holes))
                for edge, *holes in outline
            )
        ),
    ]


def _by_place(
    condition: FieldCondition,
    ctx: ResolvedQuery,
    points: type[NodePointModel | EdgePointModel] = NodePointModel,
) -> _Bool:
    """Items (or connections) with a point of this field near the place, or in the box.

    Read from their table of points, so an index finds them without reading them.
    """
    operand = condition.value
    lat, lon = points.lat, points.lon
    where: list[_Bool] = [
        points.field == condition.key,
        points.sub_key == (condition.sub_key or ""),
    ]
    if isinstance(operand, AreaRef):
        where += _in_outline(lat, lon, ctx.areas[operand.area])
    elif isinstance(operand, Box):
        east_of_west = lon >= operand.west
        west_of_east = lon <= operand.east
        where += [lat >= operand.south, lat <= operand.north]
        if operand.west <= operand.east:
            where += [east_of_west, west_of_east]
        else:
            where.append(or_(east_of_west, west_of_east))
    else:
        near = type_cast("NearPoint", operand)
        # Two points are at least as far apart as their latitudes are, so this
        # band holds every match and is what the index narrows by.
        reach = math.degrees(near.radius_m / EARTH_RADIUS_M) + 1e-9
        where += [lat >= near.lat - reach, lat <= near.lat + reach]
        where.append(_metres(lat, lon, near.lat, near.lon) <= near.radius_m)
    if points is EdgePointModel:
        return EdgeModel.id.in_(select(EdgePointModel.edge_id).where(*where))
    return NodeModel.id.in_(select(NodePointModel.node_id).where(*where))


def _field_test(
    condition: FieldCondition,
    kind: str,
    ctx: ResolvedQuery,
    attributes: _Attributes = NodeModel.attributes,
    *,
    value: _Expr | None = None,
) -> _Bool:
    """The condition's test with a complement read as its positive; never NULL.

    `value` is the field's JSONB when it is not in `attributes`, a computed field's.
    """
    if condition.op in {"near", "within", "in_area"}:
        on_edge = attributes is EdgeModel.attributes
        return _by_place(condition, ctx, EdgePointModel if on_edge else NodePointModel)
    op = COMPLEMENT_OPERATORS.get(condition.op, condition.op)
    operand = (
        None
        if condition.value is None
        else _operand(condition.value, kind, ctx, attributes)
    )
    if value is not None:
        return _never_null(_test_value(kind, op, value, operand))
    if condition.sub_key is not None:
        return _column_test(condition, kind, op, operand, attributes)
    indexed = _containment(kind, op, condition.key, operand, attributes)
    if indexed is not None:
        return indexed
    j = attributes[condition.key]
    return _never_null(_test_value(kind, op, j, operand))


def _declares(key: str, kind: str) -> _Bool:
    """The item's own overlay declares `key` with `kind` and keeps it live.

    `IS NOT NULL AND ...` is never NULL; both containments are served by the
    `extra_schema` GIN index.
    """
    overlay = NodeModel.extra_schema
    declared = overlay.contains({"properties": {key: {"x-menagerist": {"kind": kind}}}})
    archived = overlay.contains(
        {"properties": {key: {"x-menagerist": {"archived": True}}}}
    )
    return and_(overlay.isnot(None), declared, not_(archived))


def _computed_value(
    ctx: ResolvedQuery, type_slug: str | None, key: str
) -> _Expr | None:
    """The JSONB a computed field of the item type works out to, if `key` is one."""
    fields = ctx.computed.get(type_slug or "")
    if fields is None or key not in fields.computed:
        return None
    return computed_json(
        fields,
        key,
        today=ctx.today,
        related=related_sql(
            ctx.relationships,
            ctx.scope,
            related_filters(ctx.related_wheres, ctx.scope),
        ),
    )


def _field(condition: FieldCondition, ctx: ResolvedQuery) -> _Bool:
    """Only items in scope can match, complements included; stale is false.

    In scope: the named type, or an item whose own overlay declares the field.
    """
    if condition in ctx.stale:
        return false()
    if condition.field_kind is not None:
        kind: str | None = condition.field_kind
        in_scope = _declares(condition.key, condition.field_kind)
    else:
        kind = ctx.field_kinds.get(
            (condition.type or "", condition.key, condition.sub_key)
        )
        in_scope = _never_null(NodeModel.type == condition.type)
    if kind is None:
        return false()
    computed = (
        None
        if condition.sub_key is not None
        else _computed_value(ctx, condition.type, condition.key)
    )
    test = _field_test(condition, kind, ctx, value=computed)
    complement = condition.op in COMPLEMENT_OPERATORS
    return and_(in_scope, not_(test) if complement else test)


def _date(condition: DateCondition, ctx: ResolvedQuery) -> _Bool:
    stamp = {
        "created": NodeModel.created_at,
        "updated": NodeModel.updated_at,
        "edited": NodeModel.edited_at,
    }[condition.on]
    day = func.to_char(func.timezone("UTC", stamp), "YYYY-MM-DD").collate(_C)
    return _never_null(
        _ordered(condition.op, day, _operand(condition.value, "date", ctx))
    )


def _tag(condition: TagCondition) -> _Bool:
    # Containment on the non-null `tags` column: never NULL, and indexable.
    tags = NodeModel.tags
    if condition.mode == "all":
        return tags.contains(list(condition.tags))
    any_of = or_(*(tags.contains([tag]) for tag in condition.tags))
    return any_of if condition.mode == "any" else not_(any_of)


def _description(condition: DescriptionCondition) -> _Bool:
    """Never NULL; `~` is a bare ILIKE so the description trigram index serves it."""
    description = NodeModel.description
    if condition.op == "~":
        return and_(
            description.is_not(None),
            unaccent_ilike(description, like_pattern(condition.value or "")),
        )
    # A match is a boolean; `op` would type it as the text it was applied to.
    matches = description.op("~", return_type=Boolean)(_BLANK_PATTERN)
    blank = func.coalesce(matches, true())
    return blank if condition.op == "empty" else not_(blank)


def _name(condition: NameCondition) -> _Bool:
    if condition.op == "~":
        return unaccent_ilike(NodeModel.name, like_pattern(condition.value))
    return _folded(NodeModel.name) == _folded(literal(condition.value))


def _media(condition: MediaCondition, env: QueryEnv) -> _Bool:
    """Never NULL; with no external source nothing has media to match."""
    if env.external is None:
        return false()
    predicate: _Bool = env.external.media_predicate(
        condition.mode,
        condition.type,
        env.scope,
        condition.field,
        condition.cover,
    )
    return predicate


def _source_picture(
    condition: SourcePictureCondition, ctx: ResolvedQuery, env: QueryEnv
) -> _Bool:
    """Never NULL; with no external source nothing has a source picture."""
    if env.external is None:
        return false()
    predicate: _Bool = env.external.source_picture_predicate(
        condition.mode, env.scope, ctx.source_providers
    )
    return predicate


def _source_link(
    condition: SourceLinkCondition, ctx: ResolvedQuery, env: QueryEnv
) -> _Bool:
    """Never NULL; with no external source nothing is linked to one."""
    external = env.external
    if external is None:
        return false()
    if not condition.every:
        predicate: _Bool = external.source_link_predicate(
            condition.mode, env.scope, frozenset(condition.providers) or None
        )
        return predicate
    required = ctx.required_sources
    if not required:
        return false()
    complete = or_(
        *(
            and_(
                _never_null(NodeModel.type == slug),
                *(
                    external.source_link_predicate("has", env.scope, frozenset({key}))
                    for key in sorted(keys)
                ),
            )
            for slug, keys in sorted(required.items())
        )
    )
    if condition.mode == "has":
        return complete
    return and_(_never_null(NodeModel.type.in_(sorted(required))), not_(complete))


def _collection(
    condition: CollectionCondition, ctx: ResolvedQuery, env: QueryEnv
) -> _Bool:
    """On any live target (a smart one inlined); all-stale matches nothing.

    `EXISTS` and the inlined leaves are never NULL, so `none` is a plain NOT.
    """
    live = [t for t in condition.targets if not isinstance(t, StaleTarget)]
    if not live:
        return true() if condition.without_targets() else false()
    parts: list[_Bool] = []
    manual = [t.id for t in live if isinstance(t, ManualTarget)]
    if env.external is not None:
        if any(isinstance(t, EveryManualTarget) for t in live):
            parts.append(env.external.collection_predicate(None, env.scope))
        elif manual:
            parts.append(env.external.collection_predicate(manual, env.scope))
    parts.extend(
        true() if t.where is None else _group(t.where, ctx, env)
        for t in live
        if isinstance(t, SmartTarget)
    )
    any_of = or_(false(), *parts)
    return any_of if condition.mode == "any" else not_(any_of)


def _detail(child: Condition, ctx: ResolvedQuery, *, typed: bool) -> _Bool:
    """One condition on a connection's row; never NULL."""
    if isinstance(child, TextCondition):
        return edge_text(child.q)
    if isinstance(child, TypeCondition):
        return _edge_type(child, ctx)
    leaf = type_cast("FieldCondition", child)
    kind = ctx.detail_kinds.get((leaf.type or "", leaf.key, leaf.sub_key))
    if kind is None or leaf in ctx.stale_details:
        return false()
    test = _field_test(leaf, kind, ctx, EdgeModel.attributes)
    test = not_(test) if leaf.op in COMPLEMENT_OPERATORS else test
    if typed:
        return and_(
            EdgeModel.type.in_(edge_family(leaf.type or "", ctx.relationships)), test
        )
    return test


def _details(group: Group, ctx: ResolvedQuery, *, typed: bool = False) -> _Bool:
    """A connection's own fields, as one boolean over its row; never NULL.

    With `typed`, a field counts only on connections of the type it names or of
    a subtype of it, as when connections themselves are searched, and their text
    and type can be asked about too.
    """
    parts = [
        _details(child, ctx, typed=typed)
        if isinstance(child, Group)
        else _detail(child, ctx, typed=typed)
        for child in group.children
    ]
    if group.op == "and":
        return and_(*parts)
    if group.op == "or":
        return or_(*parts)
    return not_(parts[0])


def _linked(
    condition: ConnectionCondition,
    side: Literal["out", "in"],
    types: tuple[str, ...] | None,
    ctx: ResolvedQuery,
    env: QueryEnv,
) -> _Bool:
    """A live connection at one end of the item to a live far item in scope.

    `out` means the item is the edge's source. Correlated on `edges.source_id`
    or `target_id` (both indexed); the far item is joined by primary key and
    its filter is the main tree rebound to the far row.
    """
    near, far_id = (
        (EdgeModel.source_id, EdgeModel.target_id)
        if side == "out"
        else (EdgeModel.target_id, EdgeModel.source_id)
    )
    scope = env.scope
    tests: list[_Bool] = [
        near == NodeModel.id,
        EdgeModel.deleted_at.is_(None),
        owned_by(EdgeModel, scope.user_id),
    ]
    if types is not None:
        tests.append(EdgeModel.type.in_(types))
    if condition.details is not None:
        tests.append(_details(condition.details, ctx))
    if condition.mode == "to":
        tests.append(far_id == condition.item)
        return exists(select(literal(1)).select_from(EdgeModel).where(*tests))
    far = NodeModel.__table__.alias()
    tests += [
        far.c.deleted_at.is_(None),
        true() if scope.user_id is None else far.c.owner_id == scope.user_id,
    ]
    if condition.where is not None:
        tests.append(ClauseAdapter(far).traverse(_group(condition.where, ctx, env)))
    return exists(
        select(literal(1))
        .select_from(EdgeModel)
        .join(far, far.c.id == far_id)
        .where(*tests)
    )


def _deep(condition: ConnectionCondition, ctx: ResolvedQuery, env: QueryEnv) -> _Bool:
    """The item has (a matching) far item within `depth` hops of one relationship.

    A parent's walk follows whichever of its family has a direction.

    `to` is answered from the other end: the items that reach `item` by `out`
    are the ones `item` reaches by `in`, so one uncorrelated walk from `item`
    replaces a walk per row. A far-end filter needs the walk per row, written as
    a nested recursive CTE correlated to the row.
    """
    relationship = ctx.relationships[type_cast("str", condition.relationship)].followed
    direction = type_cast("ReachDirection", condition.direction)
    if condition.mode == "to":
        steps = walk(
            type_cast("uuid.UUID", condition.item),
            relationship=relationship,
            direction="in" if direction == "out" else "out",
            max_depth=condition.depth,
            scope=env.scope,
        )
        inside = select(steps.c.node_id).where(steps.c.node_id != condition.item)
        return NodeModel.id.in_(inside)
    steps = walk(
        type_cast("ColumnElement[uuid.UUID]", NodeModel.id),
        relationship=relationship,
        direction=direction,
        max_depth=condition.depth,
        scope=env.scope,
        nested=True,
    )
    tests: list[_Bool] = [steps.c.node_id != NodeModel.id]
    source: FromClause = steps
    if condition.where is not None:
        far = NodeModel.__table__.alias()
        source = steps.join(far, far.c.id == steps.c.node_id)
        tests.append(ClauseAdapter(far).traverse(_group(condition.where, ctx, env)))
    return exists(select(literal(1)).select_from(source).where(*tests))


def _compared(size: ColumnElement[int], condition: ConnectionCondition) -> _Bool:
    """`size` is at least, at most or exactly the condition's count."""
    count = type_cast("int", condition.count)
    if condition.count_op == "gte":
        return size >= count
    if condition.count_op == "lte":
        return size <= count
    return size == count


def _counted(
    condition: ConnectionCondition,
    sides: list[tuple[Literal["out", "in"], tuple[str, ...] | None]],
    ctx: ResolvedQuery,
    env: QueryEnv,
) -> _Bool:
    """How many qualifying connections the item has, or to one item, compared.

    The qualifying edges of both ends are read in one pass, so a connection is
    counted once. The far item is whichever end is not this item. With `same`
    the edges are grouped by far item and some group has to satisfy the count.
    """
    scope = env.scope
    far = NodeModel.__table__.alias()
    far_id = case(
        (EdgeModel.source_id == NodeModel.id, EdgeModel.target_id),
        else_=EdgeModel.source_id,
    )
    ends = [
        and_(
            (EdgeModel.source_id if side == "out" else EdgeModel.target_id)
            == NodeModel.id,
            true() if types is None else EdgeModel.type.in_(types),
        )
        for side, types in sides
    ]
    tests: list[_Bool] = [
        or_(*ends),
        EdgeModel.deleted_at.is_(None),
        owned_by(EdgeModel, scope.user_id),
    ]
    if condition.details is not None:
        tests.append(_details(condition.details, ctx))
    if condition.mode == "to":
        tests.append(far_id == condition.item)
    else:
        tests += [
            far.c.deleted_at.is_(None),
            true() if scope.user_id is None else far.c.owner_id == scope.user_id,
        ]
        if condition.where is not None:
            tests.append(ClauseAdapter(far).traverse(_group(condition.where, ctx, env)))
    source: FromClause = EdgeModel.__table__
    if condition.mode != "to":
        source = source.join(far, far.c.id == far_id)
    if condition.same:
        grouped = (
            select(literal(1))
            .select_from(source)
            .where(*tests)
            .group_by(far_id)
            .having(_compared(func.count(), condition))
        )
        return exists(grouped)
    total = select(func.count()).select_from(source).where(*tests).scalar_subquery()
    return _compared(total, condition)


def _connection(
    condition: ConnectionCondition, ctx: ResolvedQuery, env: QueryEnv
) -> _Bool:
    """Exists, none or to; never NULL. A stale relationship or item is false.

    `none` is the conjunction of one NOT EXISTS per end, which the planner turns
    into anti-joins over the edge indexes.
    """
    slug = condition.relationship
    info = None if slug is None else ctx.relationships.get(slug)
    if slug is not None and info is None:
        return false()
    if condition.mode == "to" and condition.item not in ctx.visible_items:
        return false()
    if condition.depth > 1:
        found_deep = _deep(condition, ctx, env)
        return not_(found_deep) if condition.mode == "none" else found_deep
    ends: tuple[Literal["out", "in"], ...] = ("out", "in")
    if info is None:
        picked = ends if condition.direction == "any" else (condition.direction,)
        sides: list[tuple[Literal["out", "in"], tuple[str, ...] | None]] = [
            (side, None) for side in picked
        ]
    else:
        sides = [
            (side, types)
            for side in ends
            if (types := info.ends_at(side, condition.direction))
        ]
    if condition.count is not None:
        if not sides:
            return false() if condition.same else _compared(literal(0), condition)
        return _counted(condition, sides, ctx, env)
    found = [_linked(condition, side, types, ctx, env) for side, types in sides]
    if condition.mode == "none":
        return and_(*(not_(each) for each in found))
    return or_(*found)


def _connection_text(q: str, env: QueryEnv) -> _Bool:
    """The text on a live connection of the item to a live item in scope has `q`."""
    pattern = like_pattern(q)
    far = NodeModel.__table__.alias()
    scope = env.scope

    def at(near: Any, far_id: Any) -> _Bool:  # noqa: ANN401
        return exists(
            select(literal(1))
            .select_from(EdgeModel)
            .join(far, far.c.id == far_id)
            .where(
                near == NodeModel.id,
                EdgeModel.deleted_at.is_(None),
                owned_by(EdgeModel, scope.user_id),
                far.c.deleted_at.is_(None),
                true() if scope.user_id is None else far.c.owner_id == scope.user_id,
                has_matching_value(EdgeModel.attributes, pattern),
            )
        )

    return or_(
        at(EdgeModel.source_id, EdgeModel.target_id),
        at(EdgeModel.target_id, EdgeModel.source_id),
    )


def _type(condition: TypeCondition) -> _Bool:
    """Any of the types (any type at all with none named), or none of them.

    An untyped item is in none of the types, so `none` with some named matches it.
    """
    has_type = NodeModel.type.is_not(None)
    if condition.mode == "any":
        return _never_null(
            NodeModel.type.in_(condition.slugs) if condition.slugs else has_type
        )
    if not condition.slugs:
        return _never_null(NodeModel.type.is_(None))
    return _never_null(
        or_(NodeModel.type.is_(None), NodeModel.type.not_in(condition.slugs))
    )


def _item_condition(condition: Condition, ctx: ResolvedQuery, env: QueryEnv) -> _Bool:
    """Type, favourite, and the conditions that need other modules' data."""
    if isinstance(condition, TypeCondition):
        return _type(condition)
    if isinstance(condition, FavouriteCondition):
        return favourite_clause(env.scope.user_id, condition.value)
    if isinstance(condition, MediaCondition):
        return _media(condition, env)
    if isinstance(condition, SourcePictureCondition):
        return _source_picture(condition, ctx, env)
    if isinstance(condition, SourceLinkCondition):
        return _source_link(condition, ctx, env)
    if isinstance(condition, CollectionCondition):
        return _collection(condition, ctx, env)
    if isinstance(condition, ConnectionCondition):
        return _connection(condition, ctx, env)
    raise AssertionError(condition)


_ITEM_CONDITIONS = (
    TypeCondition,
    FavouriteCondition,
    MediaCondition,
    SourcePictureCondition,
    SourceLinkCondition,
    RequiredCondition,
    CollectionCondition,
    ConnectionCondition,
)


def _condition(condition: Condition, ctx: ResolvedQuery, env: QueryEnv) -> _Bool:
    """One leaf; never NULL."""
    if isinstance(condition, TextCondition):
        own = search_clause(condition.q, ctx.search_exclusions)
        if not condition.connections:
            return own
        return or_(own, _connection_text(condition.q, env))
    if isinstance(condition, DescriptionCondition):
        return _description(condition)
    if isinstance(condition, NameCondition):
        return _name(condition)
    if isinstance(condition, _ITEM_CONDITIONS):
        return _item_condition(condition, ctx, env)
    if isinstance(condition, TagCondition):
        return _tag(condition)
    if isinstance(condition, DateCondition):
        return _date(condition, ctx)
    return _field(condition, ctx)


def _group(group: Group, ctx: ResolvedQuery, env: QueryEnv) -> _Bool:
    parts = [
        _group(child, ctx, env)
        if isinstance(child, Group)
        else _condition(child, ctx, env)
        for child in group.children
    ]
    if group.op == "and":
        return and_(*parts)
    if group.op == "or":
        return or_(*parts)
    return not_(parts[0])


def related_filters(
    wheres: Mapping[Related, ResolvedQuery], scope: ContentFilter | None
) -> dict[Related, _Bool]:
    """The filter of each related step, as a condition on an item (`NodeModel`).

    With no `scope` there is no viewer, so there is nothing to filter for.
    """
    if scope is None:
        return {}
    env = QueryEnv(scope=scope)
    return {
        step: true() if ctx.query.where is None else _group(ctx.query.where, ctx, env)
        for step, ctx in wheres.items()
    }


def compile_where(ctx: ResolvedQuery, env: QueryEnv) -> _Bool | None:
    """The filter as one boolean expression, or None for "everything"."""
    where = ctx.query.where
    return None if where is None else _group(where, ctx, env)


def edge_text(q: str) -> _Bool:
    """The connection's type, its own details or the name of an end item has `q`."""
    pattern = like_pattern(q.strip())
    named = exists(
        select(literal(1)).where(
            NodeModel.id.in_((EdgeModel.source_id, EdgeModel.target_id)),
            unaccent_ilike(NodeModel.name, pattern),
        )
    )
    return or_(
        unaccent_ilike(EdgeModel.type, pattern),
        has_matching_value(EdgeModel.attributes, pattern),
        named,
    )


def _edge_type(condition: TypeCondition, ctx: ResolvedQuery) -> _Bool:
    """The connection is of one of the types or their subtypes, or of none of them."""
    slugs = [
        member
        for slug in condition.slugs
        for member in edge_family(slug, ctx.relationships)
    ]
    if condition.mode == "any":
        return EdgeModel.type.in_(slugs) if slugs else true()
    return EdgeModel.type.not_in(slugs) if slugs else false()


def compile_edge_where(ctx: ResolvedQuery) -> _Bool | None:
    """The filter over connections as one boolean expression, or None for "all"."""
    where = ctx.query.where
    return None if where is None else _details(where, ctx, typed=True)


def _field_sort_expression(
    key: SortKey, ctx: ResolvedQuery, *, edges: bool = False
) -> _Expr:
    """The field's value to sort by, on items or (with `edges`) on connections."""
    kinds = ctx.detail_kinds if edges else ctx.field_kinds
    kind = kinds.get((key.type or "", key.key or "", None))
    if kind is None or key.key is None:
        return cast(null(), Text)
    computed = None if edges else _computed_value(ctx, key.type, key.key)
    j = (
        computed
        if computed is not None
        else (EdgeModel.attributes if edges else NodeModel.attributes)[key.key]
    )
    # A parent's field is read from its subtypes' rows too.
    in_family = (EdgeModel.type if edges else NodeModel.type).in_(
        _family(key, ctx, edges)
    )
    if kind in _NUMERIC:
        return case((in_family, _num(j)), else_=null())
    if kind == "money":
        return case((in_family, _num(j["value"])), else_=null())
    text = _str(j) if kind in {"date", "partialdate"} else _folded(_str(j))
    return case((in_family, text), else_=null()).collate(_C)


def _sortable_value(kind: str, j: Any) -> _Expr:  # noqa: ANN401
    """A stored value as it sorts: a number, a date, or folded text."""
    if kind in _NUMERIC:
        return _num(j)
    if kind == "money":
        return _num(j["value"])
    text = _str(j) if kind in {"date", "partialdate"} else _folded(_str(j))
    return text.collate(_C)


def _connection_sort_expression(key: SortKey, ctx: ResolvedQuery) -> _Expr:
    """The earliest (ascending) or latest (descending) value over an item's connections.

    The value is the connection's own field, or with `linked_field` the field of the
    item at its other end. Read over the item's live connections of the type or a
    subtype, at either end, to a live item in scope; NULL for an item with none that
    has the field set.
    """
    linked = key.by == "linked_field"
    kind = (ctx.field_kinds if linked else ctx.detail_kinds).get(
        (key.type or "", key.key or "", None)
    )
    slug = (key.relationship if linked else key.type) or ""
    if kind is None or key.key is None or slug not in ctx.sort_relationships:
        return cast(null(), Text)
    user_id = None if ctx.scope is None else ctx.scope.user_id
    far = NodeModel.__table__.alias()
    far_id = case(
        (EdgeModel.source_id == NodeModel.id, EdgeModel.target_id),
        else_=EdgeModel.source_id,
    )
    value = _sortable_value(
        kind, (far.c.attributes if linked else EdgeModel.attributes)[key.key]
    )
    picked = func.min(value) if key.dir == "asc" else func.max(value)
    found = (
        select(picked)
        .select_from(EdgeModel.__table__.join(far, far.c.id == far_id))
        .where(
            or_(
                EdgeModel.source_id == NodeModel.id, EdgeModel.target_id == NodeModel.id
            ),
            EdgeModel.type.in_(edge_family(slug, ctx.sort_relationships)),
            EdgeModel.deleted_at.is_(None),
            owned_by(EdgeModel, user_id),
            far.c.deleted_at.is_(None),
            true() if user_id is None else far.c.owner_id == user_id,
            far.c.type.in_(_family(key, ctx, edges=False)) if linked else true(),
        )
        .scalar_subquery()
    )
    return found if kind in _NUMERIC or kind == "money" else found.collate(_C)


def _family(key: SortKey, ctx: ResolvedQuery, edges: bool) -> tuple[str, ...]:
    """The type a sort key names and its subtypes."""
    slug = key.type or ""
    if edges:
        return edge_family(slug, ctx.relationships)
    return (slug, *ctx.families.get(slug, ()))


def _distance_sort_expression(
    key: SortKey, ctx: ResolvedQuery, *, edges: bool = False
) -> _Expr:
    """Metres from the key's point to the row's place; NULL for one with none."""
    kinds = ctx.detail_kinds if edges else ctx.field_kinds
    if (key.type or "", key.key or "", None) not in kinds:
        return cast(null(), Float)
    points = EdgePointModel if edges else NodePointModel
    owner = EdgePointModel.edge_id if edges else NodePointModel.node_id
    row = EdgeModel if edges else NodeModel
    metres = _metres(points.lat, points.lon, key.lat or 0.0, key.lon or 0.0)
    place = select(metres).where(
        owner == row.id,
        points.field == key.key,
        points.sub_key == "",
        points.position == 0,
    )
    in_family = row.type.in_(_family(key, ctx, edges))
    return case((in_family, place.scalar_subquery()), else_=null())


def _epoch(stamp: SQLColumnExpression[Any]) -> _Expr:
    """Seconds since the epoch; `timezone` makes it IMMUTABLE, so indexable."""
    return cast(func.extract("epoch", func.timezone("UTC", stamp)), Float)


def _sort_expression(key: SortKey, ctx: ResolvedQuery, *, edges: bool = False) -> _Expr:
    row = EdgeModel if edges else NodeModel
    if key.by == "name":
        return _folded(NodeModel.name).collate(_C)
    if key.by == "created":
        return _epoch(row.created_at)
    if key.by == "updated":
        return _epoch(row.updated_at)
    if key.by == "edited":
        return _epoch(NodeModel.edited_at)
    if key.by == "distance":
        return _distance_sort_expression(key, ctx, edges=edges)
    if key.by == "relevance":
        return relevance_expression(key.q or "")
    if key.by in {"connection_field", "linked_field"}:
        return _connection_sort_expression(key, ctx)
    return _field_sort_expression(key, ctx, edges=edges)


# Sorts of a value an item may lack.
_MAY_BE_NULL: Final = frozenset(
    {"field", "connection_field", "linked_field", "distance"}
)


def sort_expressions(ctx: ResolvedQuery, *, edges: bool = False) -> list[_Expr]:
    """One expression per sort key, in order; each yields the hit's sort value."""
    return [_sort_expression(key, ctx, edges=edges) for key in ctx.query.sort]


def order_by(
    ctx: ResolvedQuery,
    exprs: list[_Expr],
    id_column: SQLColumnExpression[uuid.UUID] = NodeModel.id,
) -> list[_Expr]:
    """ORDER BY terms: each key, then id.

    Field keys sort nulls last. Name and the timestamps cannot be NULL, so they
    omit it, which lets an index on them (or a backward scan) serve the order.
    """
    terms = []
    for expr, key in zip(exprs, ctx.query.sort, strict=True):
        term = expr.desc() if key.dir == "desc" else expr.asc()
        terms.append(term.nulls_last() if key.by in _MAY_BE_NULL else term)
    return [*terms, id_column.asc()]


def after_clause(
    ctx: ResolvedQuery,
    exprs: list[_Expr],
    cursor: Cursor,
    id_column: SQLColumnExpression[uuid.UUID] = NodeModel.id,
) -> _Bool:
    """Rows strictly after `cursor` in the order `order_by` produces.

    Works when the cursor row itself is gone: only its values are used.
    """
    branches: list[_Bool] = []
    equal: list[_Bool] = []
    for expr, key, value in zip(exprs, ctx.query.sort, cursor.sort_values, strict=True):
        if value is None:
            # Nulls sort last, so nothing non-null comes after a null.
            later: _Bool = false()
            same: _Bool = expr.is_(None)
        else:
            beyond = expr < value if key.dir == "desc" else expr > value
            later = or_(beyond, expr.is_(None))
            same = expr == value
        branches.append(and_(*equal, later))
        equal.append(same)
    branches.append(and_(*equal, id_column > cursor.id))
    after = or_(*branches)
    if not ctx.query.sort:
        return after
    first, value = ctx.query.sort[0], cursor.sort_values[0]
    if first.by in _MAY_BE_NULL or value is None:
        return after
    # Implied by `after`; as a plain range it lets an index start at the cursor.
    bound = exprs[0] <= value if first.dir == "desc" else exprs[0] >= value
    return and_(bound, after)
