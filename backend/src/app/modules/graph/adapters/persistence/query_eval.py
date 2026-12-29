"""Evaluate a query tree against a node in Python.

The reference semantics: `query_sql.py` must agree with this module on every
scenario in `test_node_search.py`.
"""

import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any, Final, cast

from app.modules.graph.adapters.persistence.related_eval import (
    connections_of,
    related_values,
)
from app.modules.graph.adapters.persistence.text_match import (
    description_blank,
    fold,
    scalar_values,
    sort_key,
    text_matches,
)
from app.modules.graph.application.get_computed_values import compute_for
from app.modules.graph.domain.expression import related_steps
from app.modules.graph.domain.expression_functions import Money as ComputedMoney, Value
from app.modules.graph.domain.location import (
    AreaRef,
    distance_m,
    in_box,
    in_outline,
    point_of,
)
from app.modules.graph.domain.query import (
    COMPLEMENT_OPERATORS,
    CollectionCondition,
    Condition,
    ConnectionCondition,
    Cursor,
    DateCondition,
    DescriptionCondition,
    EdgeHit,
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
    SearchHit,
    SmartTarget,
    SortKey,
    SortValue,
    SourceLinkCondition,
    SourcePictureCondition,
    StaleTarget,
    TagCondition,
    TextCondition,
    TypeCondition,
    edge_family,
)
from app.shared_kernel.dates import DateParts
from app.shared_kernel.text import ELSEWHERE, score

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.modules.graph.adapters.persistence.query_env import QueryEnv
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.location import Box, NearPoint
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.reach import ReachDirection
    from app.shared_kernel.outline import Outline

_NUMERIC = frozenset({"number", "duration", "rating"})
_TEXTUAL = frozenset({"text", "url", "email", "phone", "longtext"})
_MISSING = object()


def _number(value: object) -> float | None:
    """The value as a float, or None if it is not a number a float can hold."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    # Exact for ints; also rejects NaN and infinity. Matches `_num` in SQL.
    if not abs(value) <= sys.float_info.max:
        return None
    return float(value)


def _compare(op: str, left: Any, right: Any) -> bool:  # noqa: ANN401
    match op:
        case "=":
            return bool(left == right)
        case ">":
            return bool(left > right)
        case ">=":
            return bool(left >= right)
        case "<":
            return bool(left < right)
        case "<=":
            return bool(left <= right)
    raise AssertionError(op)


def _is_empty(value: object) -> bool:
    return value is None or value in ("", [])


def _reference(operand: FieldReference, node: _Holder, kind: str) -> Any:  # noqa: ANN401
    """Read the referenced attribute as `kind`, or `_MISSING` if unusable."""
    other = node.attributes.get(operand.key)
    if kind == "money":
        if not isinstance(other, Mapping):
            return _MISSING
        amount = _number(other.get("value"))
        if amount is None:
            return _MISSING
        return Money(value=amount, currency=str(other.get("currency")))
    if kind == "date":
        return other if isinstance(other, str) else _MISSING
    number = _number(other)
    return _MISSING if number is None else number


# Anything with field values: an item or a connection.
@dataclass(frozen=True, kw_only=True)
class _WithComputed:
    """An item as a search reads it: stored attributes and computed values."""

    type: str | None
    attributes: Mapping[str, Any]


type _Holder = Node | Edge | _WithComputed


def json_value(value: Value | None) -> object:
    """A computed value written as the JSON a stored one of that type has."""
    match value:
        case None | bool() | str():
            return value
        case Decimal():
            return float(value)
        case DateParts():
            return value.iso()
        case date():
            return value.isoformat()
        case ComputedMoney():
            return {"value": float(value.amount), "currency": value.currency}
    raise AssertionError(value)  # pragma: no cover


def related_matchers(
    wheres: Mapping[Related, ResolvedQuery], env: QueryEnv
) -> dict[Related, Callable[[Node], bool]]:
    """Whether an item satisfies the filter of each related step that has one."""

    def matcher(ctx: ResolvedQuery) -> Callable[[Node], bool]:
        where = ctx.query.where
        return lambda far: where is None or matches(far, where, ctx, env)

    return {step: matcher(ctx) for step, ctx in wheres.items()}


def _with_computed(
    node: Node,
    type_slug: str | None,
    ctx: ResolvedQuery,
    env: QueryEnv | None = None,
) -> Node | _WithComputed:
    """`node` with its computed fields' values among its attributes, if any are read."""
    fields = ctx.computed.get(type_slug or "")
    if fields is None:
        return node
    steps = {
        step
        for expression in fields.expressions.values()
        for step in related_steps(expression)
    }
    related = (
        related_values(
            node,
            steps,
            relationships=ctx.relationships,
            connected=connections_of(
                node, None if env is None else env.links, ctx.scope
            ),
            filters=None if env is None else related_matchers(ctx.related_wheres, env),
        )
        if steps
        else None
    )
    values = {
        found.key: json_value(found.value)
        for found in compute_for(fields, dict(node.attributes), ctx.today, related)
    }
    return _WithComputed(type=node.type, attributes={**node.attributes, **values})


def _resolve(operand: Operand, node: _Holder, kind: str, today: date) -> Any:  # noqa: ANN401
    """Turn an operand into a plain comparable value, or `_MISSING`."""
    if isinstance(operand, tuple):
        parts = [_resolve(item, node, kind, today) for item in operand]
        return _MISSING if any(p is _MISSING for p in parts) else tuple(parts)
    if isinstance(operand, RelativeDate):
        return operand.resolve(today).isoformat()
    if isinstance(operand, FieldReference):
        return _reference(operand, node, kind)
    return operand


def _test_numeric(op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    number = _number(value)
    if number is None:
        return False
    if op == "between":
        return bool(operand[0] <= number <= operand[1])
    return _compare(op, number, operand)


def _test_money(op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    if not isinstance(value, Mapping):
        return False
    amount = _number(value.get("value"))
    if amount is None:
        return False
    if op == "between":
        low, high = operand
        return bool(
            value.get("currency") == low.currency == high.currency
            and low.value <= amount <= high.value
        )
    return value.get("currency") == operand.currency and _compare(
        op, amount, operand.value
    )


def _test_location(op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    point = point_of(value)
    if point is None:
        return False
    lat, lon = point
    if op == "within":
        return in_box(lat, lon, cast("Box", operand))
    if op == "in_area":
        return in_outline(lat, lon, cast("Outline", operand))
    near = cast("NearPoint", operand)
    return distance_m(near.lat, near.lon, lat, lon) <= near.radius_m


def _test_date(op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    if not isinstance(value, str):
        return False
    if op == "between":
        return bool(operand[0] <= value <= operand[1])
    return _compare(op, value, operand)


def _test_partial_date(op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    """Compare only as many characters as the operand gives (year, month, day)."""
    if not isinstance(value, str):
        return False
    if op == "between":
        low, high = operand
        return bool(value[: len(low)] >= low and value[: len(high)] <= high)
    return _compare(op, value[: len(operand)], operand)


def _test_text(kind: str, op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    """Text kinds fold case and accents; a choice is compared exactly."""
    if not isinstance(value, str):
        return False
    if kind == "choice":
        return value == operand if op == "=" else value in operand
    folded = fold(value)
    if op == "~":
        return bool(fold(operand) in folded)
    if op == "in":
        return folded in {fold(item) for item in operand}
    return bool(folded == fold(operand))


def _test_checklist(op: str, value: object) -> bool:
    if not isinstance(value, list):
        return False
    rows = [row for row in value if isinstance(row, Mapping)]
    open_rows = any(row.get("done") is not True for row in rows)
    return open_rows if op == "incomplete" else bool(rows) and not open_rows


_PLAIN_TESTS: Final[Mapping[str, Callable[[str, object, Any], bool]]] = {
    "money": _test_money,
    "location": _test_location,
    "date": _test_date,
    "partialdate": _test_partial_date,
}


def _test(kind: str, op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    """Whether a present, non-null `value` satisfies `op` against `operand`."""
    if kind in _NUMERIC:
        return _test_numeric(op, value, operand)
    plain = _PLAIN_TESTS.get(kind)
    if plain is not None:
        return plain(op, value, operand)
    if kind in _TEXTUAL or kind == "choice":
        return _test_text(kind, op, value, operand)
    if kind == "boolean":
        return value is operand
    if kind == "multichoice":
        return isinstance(value, list) and all(item in value for item in operand)
    return _test_checklist(op, value)


def _candidates(node: _Holder, condition: FieldCondition) -> list[object]:
    value = node.attributes.get(condition.key)
    if condition.sub_key is None:
        return [value]
    if not isinstance(value, list):
        return []
    return [row.get(condition.sub_key) for row in value if isinstance(row, Mapping)]


def _candidate_hit(kind: str, op: str, value: object, operand: Any) -> bool:  # noqa: ANN401
    if op == "empty":
        return _is_empty(value)
    if op == "not_empty":
        return not _is_empty(value)
    return value is not None and _test(kind, op, value, operand)


def _column_filled(node: _Holder, condition: FieldCondition) -> bool:
    """Whether some row holds a non-empty value in the table column."""
    return any(not _is_empty(value) for value in _candidates(node, condition))


def _declares(extra_schema: Mapping[str, Any] | None, key: str, kind: str) -> bool:
    """Whether the item's own overlay declares `key` with `kind` and keeps it live."""
    props = (extra_schema or {}).get("properties")
    prop = props.get(key) if isinstance(props, Mapping) else None
    meta = prop.get("x-menagerist") if isinstance(prop, Mapping) else None
    return (
        isinstance(meta, Mapping)
        and meta.get("kind") == kind
        and meta.get("archived") is not True
    )


def _scope(node: Node, condition: FieldCondition, ctx: ResolvedQuery) -> str | None:
    """The field's kind if `node` is in the condition's scope, else None."""
    if condition.field_kind is not None:
        declared = _declares(node.extra_schema, condition.key, condition.field_kind)
        return condition.field_kind if declared else None
    kind = ctx.field_kinds.get((condition.type or "", condition.key, condition.sub_key))
    return kind if node.type == condition.type else None


def _field_matches(
    node: Node, condition: FieldCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    if condition in ctx.stale:
        return False
    kind = _scope(node, condition, ctx)
    if kind is None:
        return False
    holder = (
        node
        if condition.sub_key is not None
        else _with_computed(node, condition.type, ctx, env)
    )
    return _value_matches(holder, condition, kind, ctx)


def _value_matches(
    node: _Holder, condition: FieldCondition, kind: str, ctx: ResolvedQuery
) -> bool:
    """Whether the field's value on an item or a connection satisfies the test."""
    positive = COMPLEMENT_OPERATORS.get(condition.op)
    if positive is not None:
        return not _value_matches(node, replace(condition, op=positive), kind, ctx)
    if condition.sub_key is not None and condition.op in {"empty", "not_empty"}:
        return _column_filled(node, condition) == (condition.op == "not_empty")
    operand: Any = None
    if condition.value is not None:
        operand = _resolve(condition.value, node, kind, ctx.today)
        if operand is _MISSING:
            return False
    if isinstance(operand, AreaRef):
        # Unknown areas are stale, so this one is here.
        operand = ctx.areas[operand.area]
    return any(
        _candidate_hit(kind, condition.op, value, operand)
        for value in _candidates(node, condition)
    )


def _date_matches(node: Node, condition: DateCondition, ctx: ResolvedQuery) -> bool:
    stamp = {
        "created": node.created_at,
        "updated": node.updated_at,
        "edited": node.edited_at,
    }[condition.on]
    if stamp is None:
        return False
    day = stamp.astimezone(UTC).date().isoformat()
    operand = _resolve(condition.value, node, "date", ctx.today)
    if condition.op == "between":
        return bool(operand[0] <= day <= operand[1])
    return _compare(condition.op, day, operand)


def _tag_matches(node: Node, condition: TagCondition) -> bool:
    held = set(node.tags)
    wanted = set(condition.tags)
    return {
        "any": bool(held & wanted),
        "all": wanted <= held,
        "none": not held & wanted,
    }[condition.mode]


def _description_matches(node: Node, condition: DescriptionCondition) -> bool:
    if condition.op == "~":
        return fold(condition.value or "") in fold(node.description or "")
    return description_blank(node.description) == (condition.op == "empty")


def _name_matches(node: Node, condition: NameCondition) -> bool:
    if condition.op == "~":
        return fold(condition.value) in fold(node.name)
    return fold(condition.value) == fold(node.name)


def _source_picture_matches(
    node: Node, condition: SourcePictureCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    if env.external is None:
        return False
    return env.external.source_picture_matches(
        node.id, condition.mode, env.scope, ctx.source_providers
    )


def _source_link_matches(
    node: Node, condition: SourceLinkCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    external = env.external
    if external is None:
        return False
    if not condition.every:
        return external.source_link_matches(
            node.id,
            condition.mode,
            env.scope,
            frozenset(condition.providers) or None,
        )
    keys = ctx.required_sources.get(node.type or "")
    if not keys:
        return False
    complete = all(
        external.source_link_matches(node.id, "has", env.scope, frozenset({key}))
        for key in keys
    )
    return complete == (condition.mode == "has")


def _media_matches(node: Node, condition: MediaCondition, env: QueryEnv) -> bool:
    if env.external is None:
        return False
    return env.external.media_matches(
        node.id,
        condition.mode,
        condition.type,
        env.scope,
        condition.field,
        condition.cover,
    )


def _collection_matches(
    node: Node, condition: CollectionCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    """On any live target; `none` negates that, but all-stale matches nothing."""
    live = [t for t in condition.targets if not isinstance(t, StaleTarget)]
    if not live:
        return condition.without_targets()
    manual = [t.id for t in live if isinstance(t, ManualTarget)]
    every = any(isinstance(t, EveryManualTarget) for t in live)
    on_manual = (
        env.external is not None
        and (every or bool(manual))
        and env.external.collection_matches(
            node.id, None if every else manual, env.scope
        )
    )
    on_smart = any(
        t.where is None or matches(node, t.where, ctx, env)
        for t in live
        if isinstance(t, SmartTarget)
    )
    return (on_manual or on_smart) == (condition.mode == "any")


type EdgeText = Callable[[Edge, str], bool]


def _edge_type_matches(
    edge: Edge, condition: TypeCondition, ctx: ResolvedQuery
) -> bool:
    """Whether the connection is of one of the types or their subtypes, or none."""
    slugs = [m for s in condition.slugs for m in edge_family(s, ctx.relationships)]
    if condition.mode == "any":
        return edge.type in slugs if slugs else True
    return edge.type not in slugs if slugs else False


def _detail_matches(
    edge: Edge,
    condition: Condition,
    ctx: ResolvedQuery,
    *,
    typed: bool,
    text: EdgeText | None,
) -> bool:
    """Whether one condition on a connection holds."""
    if isinstance(condition, TextCondition):
        return text is not None and text(edge, condition.q)
    if isinstance(condition, TypeCondition):
        return _edge_type_matches(edge, condition, ctx)
    leaf = cast("FieldCondition", condition)
    kind = ctx.detail_kinds.get((leaf.type or "", leaf.key, leaf.sub_key))
    if kind is None or leaf in ctx.stale_details:
        return False
    if typed and edge.type not in edge_family(leaf.type or "", ctx.relationships):
        return False
    return _value_matches(edge, leaf, kind, ctx)


def _details_match(
    edge: Edge,
    group: Group,
    ctx: ResolvedQuery,
    *,
    typed: bool = False,
    text: EdgeText | None = None,
) -> bool:
    """Whether the connection's own fields satisfy `group`.

    With `typed`, a field counts only on connections of the type it names or of a
    subtype of it, as when connections themselves are searched; a connection's
    text and type can then be asked about too, `text` saying whether a connection's
    type, details or end items hold some words.
    """

    def holds(child: Group | Condition) -> bool:
        if isinstance(child, Group):
            return _details_match(edge, child, ctx, typed=typed, text=text)
        return _detail_matches(edge, child, ctx, typed=typed, text=text)

    results = (holds(child) for child in group.children)
    if group.op == "and":
        return all(results)
    if group.op == "or":
        return any(results)
    return not next(iter(results))


def edge_matches(edge: Edge, group: Group, ctx: ResolvedQuery, text: EdgeText) -> bool:
    """Whether a connection satisfies a filter over connections."""
    return _details_match(edge, group, ctx, typed=True, text=text)


def _direction_ok(edge: Edge, node: Node, condition: ConnectionCondition) -> bool:
    """Whether the edge touches `node` at the end the direction asks for."""
    if condition.direction == "any":
        return True
    near = edge.source_id if condition.direction == "out" else edge.target_id
    return near == node.id


def _deep_matches(
    node: Node, condition: ConnectionCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    """A connection followed through several hops, to an item or one matching `where`.

    Parsing guarantees a named relationship and a direction of `out` or `in`;
    resolution has already dropped a relationship with nothing to follow.
    """
    relationship = ctx.relationships[cast("str", condition.relationship)].followed
    found = env.links is not None and any(
        (condition.mode != "to" or far.id == condition.item)
        and (condition.where is None or matches(far, condition.where, ctx, env))
        for far in env.links.reached(
            node.id,
            relationship=relationship,
            direction=cast("ReachDirection", condition.direction),
            max_depth=condition.depth,
            scope=env.scope,
        )
    )
    return found != (condition.mode == "none")


def _connection_matches(
    node: Node, condition: ConnectionCondition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    """A live connection to a live far item in scope; stale matches nothing.

    A relationship or item that no longer resolves makes the condition false,
    for `none` as well.
    """
    slug = condition.relationship
    info = None if slug is None else ctx.relationships.get(slug)
    if slug is not None and info is None:
        return False
    if condition.mode == "to" and condition.item not in ctx.visible_items:
        return False
    if condition.depth > 1:
        return _deep_matches(node, condition, ctx, env)
    qualifying = [
        far.id
        for edge, far in (
            env.links.connected(node.id, env.scope) if env.links is not None else ()
        )
        if (
            _direction_ok(edge, node, condition)
            if info is None
            else info.counts(
                edge.type,
                condition.direction,
                at_source=edge.source_id == node.id,
                at_target=edge.target_id == node.id,
            )
        )
        and (condition.mode != "to" or far.id == condition.item)
        and (condition.where is None or matches(far, condition.where, ctx, env))
        and (condition.details is None or _details_match(edge, condition.details, ctx))
    ]
    if condition.count is not None:
        sizes = Counter(qualifying).values() if condition.same else [len(qualifying)]
        wanted = any if condition.same else all
        return wanted(_compared(size, condition) for size in sizes)
    return bool(qualifying) != (condition.mode == "none")


def _compared(size: int, condition: ConnectionCondition) -> bool:
    """Whether a number of connections is at least, at most or exactly the count."""
    if condition.count_op == "gte":
        return size >= cast("int", condition.count)
    if condition.count_op == "lte":
        return size <= cast("int", condition.count)
    return size == condition.count


def _type_matches(node: Node, condition: TypeCondition) -> bool:
    """As the SQL: any of the types (any type at all with none named), or none."""
    if condition.mode == "any":
        if not condition.slugs:
            return node.type is not None
        return node.type in condition.slugs
    if not condition.slugs:
        return node.type is None
    return node.type is None or node.type not in condition.slugs


def _item_condition(
    node: Node, condition: Condition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    """Type, favourite, and the conditions that need other modules' data."""
    if isinstance(condition, TypeCondition):
        return _type_matches(node, condition)
    if isinstance(condition, FavouriteCondition):
        return node.favourite == condition.value
    if isinstance(condition, MediaCondition):
        return _media_matches(node, condition, env)
    if isinstance(condition, SourcePictureCondition):
        return _source_picture_matches(node, condition, ctx, env)
    if isinstance(condition, SourceLinkCondition):
        return _source_link_matches(node, condition, ctx, env)
    if isinstance(condition, CollectionCondition):
        return _collection_matches(node, condition, ctx, env)
    if isinstance(condition, ConnectionCondition):
        return _connection_matches(node, condition, ctx, env)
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


def _condition(
    node: Node, condition: Condition, ctx: ResolvedQuery, env: QueryEnv
) -> bool:
    if isinstance(condition, TextCondition):
        needle = fold(condition.q)
        if text_matches(node, needle, ctx.search_exclusions):
            return True
        return (
            condition.connections
            and env.links is not None
            and any(
                needle in fold(text)
                for edge, _ in env.links.connected(node.id, env.scope)
                for text in scalar_values(edge.attributes)
            )
        )
    if isinstance(condition, DescriptionCondition):
        return _description_matches(node, condition)
    if isinstance(condition, NameCondition):
        return _name_matches(node, condition)
    if isinstance(condition, _ITEM_CONDITIONS):
        return _item_condition(node, condition, ctx, env)
    if isinstance(condition, TagCondition):
        return _tag_matches(node, condition)
    if isinstance(condition, DateCondition):
        return _date_matches(node, condition, ctx)
    return _field_matches(node, condition, ctx, env)


def matches(node: Node, group: Group, ctx: ResolvedQuery, env: QueryEnv) -> bool:
    """Whether `node` satisfies the filter tree."""
    results = (
        matches(node, child, ctx, env)
        if isinstance(child, Group)
        else _condition(node, child, ctx, env)
        for child in group.children
    )
    if group.op == "and":
        return all(results)
    if group.op == "or":
        return any(results)
    return not next(iter(results))


def _field_sort_value(
    node: _Holder,
    key: SortKey,
    ctx: ResolvedQuery,
    *,
    edges: bool = False,
    env: QueryEnv | None = None,
) -> SortValue:
    kinds = ctx.detail_kinds if edges else ctx.field_kinds
    kind = kinds.get((key.type or "", key.key or "", None))
    family = (
        edge_family(key.type or "", ctx.relationships)
        if edges
        else (key.type, *ctx.families.get(key.type or "", ()))
    )
    if kind is None or node.type not in family:
        return None
    holder = node if edges else _with_computed(cast("Node", node), key.type, ctx, env)
    value = holder.attributes.get(key.key or "")
    if key.by == "distance":
        point = point_of(value)
        if point is None:
            return None
        return distance_m(key.lat or 0.0, key.lon or 0.0, *point)
    return _sortable(value, kind)


def _sortable(value: object, kind: str) -> SortValue:
    """A field's value as it sorts: a number, a date as written, or folded text."""
    if kind in _NUMERIC:
        return _number(value)
    if kind == "money":
        return _number(value.get("value")) if isinstance(value, Mapping) else None
    if not isinstance(value, str):
        return None
    return value if kind in {"date", "partialdate"} else sort_key(value)


def _connection_sort_value(
    node: Node, key: SortKey, ctx: ResolvedQuery, env: QueryEnv | None
) -> SortValue:
    """The earliest (ascending) or latest (descending) value over an item's connections.

    The value is the connection's own field, or with `linked_field` the field of the
    item at its other end. Every live connection of the type or a subtype counts, at
    either end, to an item in scope; an item with none that has the field set has
    nothing to sort by.
    """
    linked = key.by == "linked_field"
    kinds = ctx.field_kinds if linked else ctx.detail_kinds
    kind = kinds.get((key.type or "", key.key or "", None))
    slug = (key.relationship if linked else key.type) or ""
    if kind is None or slug not in ctx.sort_relationships or env is None:
        return None
    family = edge_family(slug, ctx.sort_relationships)
    types = (key.type, *ctx.families.get(key.type or "", ()))
    links = env.links.connected(node.id, env.scope) if env.links is not None else ()
    values = [
        value
        for edge, far in links
        if edge.type in family
        and (not linked or far.type in types)
        and (
            value := _sortable(
                (far if linked else edge).attributes.get(key.key or ""), kind
            )
        )
        is not None
    ]
    if not values:
        return None
    return cast("SortValue", (min if key.dir == "asc" else max)(values))


def sort_values(
    node: Node, ctx: ResolvedQuery, env: QueryEnv | None = None
) -> tuple[SortValue, ...]:
    """The value of each sort key for `node` (None sorts last)."""
    values: list[SortValue] = []
    for key in ctx.query.sort:
        if key.by == "name":
            values.append(sort_key(node.name))
        elif key.by == "created":
            values.append(node.created_at.timestamp())
        elif key.by == "updated":
            values.append(node.updated_at.timestamp())
        elif key.by == "edited":
            values.append(
                None if node.edited_at is None else node.edited_at.timestamp()
            )
        elif key.by == "relevance":
            # A match in neither name nor description (a field value) is `ELSEWHERE`.
            values.append(
                score(key.q or "", node.name, node.description, fuzzy=True) or ELSEWHERE
            )
        elif key.by in {"connection_field", "linked_field"}:
            values.append(_connection_sort_value(node, key, ctx, env))
        else:
            values.append(_field_sort_value(node, key, ctx, env=env))
    return tuple(values)


def edge_sort_values(edge: Edge, ctx: ResolvedQuery) -> tuple[SortValue, ...]:
    """The value of each sort key for a connection (None sorts last)."""
    values: list[SortValue] = []
    for key in ctx.query.sort:
        if key.by == "created":
            values.append(edge.created_at.timestamp())
        elif key.by == "updated":
            values.append(edge.updated_at.timestamp())
        else:
            values.append(_field_sort_value(edge, key, ctx, edges=True))
    return tuple(values)


def _order(left: SortValue, right: SortValue, *, desc: bool) -> int:
    """Negative when `left` sorts first; None is always last."""
    if left is None and right is None:
        return 0
    if left is None:
        return 1
    if right is None:
        return -1
    result = (left > right) - (left < right)  # type: ignore[operator]
    return -result if desc else result


def _value_at(hit: SearchHit | EdgeHit, *, index: int) -> str | float:
    """The non-null sort value at `index`."""
    return cast("str | float", hit.sort_values[index])


def order_hits[Hit: (SearchHit, EdgeHit)](
    hits: list[Hit], sort: tuple[SortKey, ...]
) -> list[Hit]:
    """`hits` in the order of `sort`: nulls last, ties left in their given order."""
    # Stable passes from the last key to the first give the multi-key order.
    for index in reversed(range(len(sort))):
        present = [h for h in hits if h.sort_values[index] is not None]
        absent = [h for h in hits if h.sort_values[index] is None]
        present.sort(
            key=partial(_value_at, index=index), reverse=sort[index].dir == "desc"
        )
        hits = present + absent
    return hits


def is_after(
    hit: SearchHit | EdgeHit, cursor: Cursor, sort: tuple[SortKey, ...]
) -> bool:
    """Whether `hit` sorts strictly after the cursor row."""
    for index, key in enumerate(sort):
        order = _order(
            hit.sort_values[index], cursor.sort_values[index], desc=key.dir == "desc"
        )
        if order:
            return order > 0
    row = hit.node if isinstance(hit, SearchHit) else hit.edge
    return row.id > cursor.id
