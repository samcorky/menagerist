"""Evaluate aggregate measures over items in memory.

The twin of `aggregate_sql`: the same items give the same answers, to the same
number of decimal places. Both read a value the way a search reads a field, and
leave an item out of a measure when its field is empty or of another shape.
"""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from copy import copy
from datetime import date  # noqa: TC003
from decimal import Decimal
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.query_env import QueryEnv
from app.modules.graph.adapters.persistence.query_eval import (
    _number,
    json_value,
    related_matchers,
)
from app.modules.graph.adapters.persistence.related_eval import (
    connections_of,
    related_values,
)
from app.modules.graph.application.get_computed_values import compute_for
from app.modules.graph.domain.aggregate import (
    MONEY,
    CurrencyValue,
    GroupValue,
    MeasureValue,
    ResolvedGroup,
    ResolvedMeasure,
    tidy,
)
from app.modules.graph.domain.expression import related_steps

if TYPE_CHECKING:
    import uuid

    from app.modules.graph.adapters.persistence.query_env import Links
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.node import Node
    from app.shared_kernel.content_filter import ContentFilter

# A node's live connections, each with the item at the far end.
type Neighbours = Callable[[Node], Sequence[tuple[Edge, Node]]]

_NUMERIC = frozenset({"number", "duration", "rating"})

type _Value = Decimal | str | bool


def _decimal(value: object) -> Decimal | None:
    """A JSON number as the exact decimal its text spells, or None if it is not one."""
    number = _number(value)
    if number is None:
        return None
    return Decimal(value) if isinstance(value, int) else Decimal(repr(number))


_POINT = ("lat", "lon")


def _scalar(kind: str, raw: object, fn: str = "count") -> _Value | None:
    if kind in _NUMERIC:
        return _decimal(raw)
    if kind == "boolean":
        return raw if isinstance(raw, bool) else None
    if kind == "location":
        # Only that there is a point matters: locations are counted, not compared.
        point = raw if isinstance(raw, Mapping) else {}
        if fn == "distinct":
            country = point.get("country")
            return country if isinstance(country, str) else None
        return "" if all(_decimal(point.get(k)) is not None for k in _POINT) else None
    return raw if isinstance(raw, str) else None


def with_computed(
    nodes: Iterable[Node],
    measures: Sequence[ResolvedMeasure],
    today: date,
    links: Links | None = None,
    scope: ContentFilter | None = None,
) -> list[Node]:
    """The nodes with the computed fields the measures read worked out.

    The value is the JSON a stored one of that kind has, so a measure reads it as it
    reads a stored field. A node is copied; the stored one is not touched.
    """
    computed = {slug: f for m in measures for slug, f in m.computed.items()}
    relationships = {slug: i for m in measures for slug, i in m.relationships.items()}
    filters = (
        None
        if scope is None
        else related_matchers(
            {s: q for m in measures for s, q in m.related_wheres.items()},
            QueryEnv(scope=scope, links=links),
        )
    )
    shown: list[Node] = []
    for node in nodes:
        fields = computed.get(node.type or "")
        if fields is None:
            shown.append(node)
            continue
        steps = {
            step
            for expression in fields.expressions.values()
            for step in related_steps(expression)
        }
        related = (
            related_values(
                node,
                steps,
                relationships=relationships,
                connected=connections_of(node, links, scope),
                filters=filters,
            )
            if steps
            else None
        )
        worked = {
            found.key: json_value(found.value)
            for found in compute_for(fields, dict(node.attributes), today, related)
        }
        worked_out = copy(node)
        worked_out.attributes = {**node.attributes, **worked}
        shown.append(worked_out)
    return shown


def _read(
    node: Node | Edge, measure: ResolvedMeasure
) -> tuple[str | None, _Value | None]:
    """The currency (money only) and value a node gives the measure, if any."""
    kind = measure.kind or ""
    for source in measure.sources:
        if node.type not in source.types:
            continue
        raw = node.attributes.get(source.key)
        if kind != MONEY:
            return None, _scalar(kind, raw, measure.measure.fn)
        if not isinstance(raw, Mapping):
            return None, None
        currency = raw.get("currency")
        amount = _decimal(raw.get("value"))
        if not isinstance(currency, str) or amount is None:
            return None, None
        return currency, amount
    return None, None


def _holds(node: Node | Edge, measure: ResolvedMeasure) -> bool:
    """Whether the node's type has the field the measure reads."""
    return any(node.type in source.types for source in measure.sources)


def _apply(fn: str, values: Sequence[_Value]) -> float | int | str | None:
    if fn in {"count", "distinct"}:
        return len(values) if fn == "count" else len(set(values))
    if not values:
        return None
    if fn in {"sum", "avg"}:
        total = sum((v for v in values if isinstance(v, Decimal)), Decimal(0))
        return tidy(total if fn == "sum" else total / len(values))
    pick = min if fn == "min" else max
    best = pick(values)
    return float(best) if isinstance(best, Decimal) else str(best)


def measure_values(
    nodes: Iterable[Node | Edge], measures: Sequence[ResolvedMeasure]
) -> list[MeasureValue]:
    """One value per measure over the nodes the query matched, or their connections."""
    matched = list(nodes)
    answers: list[MeasureValue] = []
    for measure in measures:
        fn = measure.measure.fn
        if not measure.sources:
            answers.append(MeasureValue(value=len(matched)))
            continue
        reads = [_read(node, measure) for node in matched]
        if not measure.per_currency:
            values = [value for _, value in reads if value is not None]
            if fn == "missing":
                held = [n for n in matched if _holds(n, measure)]
                answers.append(MeasureValue(value=len(held) - len(values)))
                continue
            answers.append(MeasureValue(value=_apply(fn, values)))
            continue
        by_currency: dict[str, list[_Value]] = defaultdict(list)
        for currency, value in reads:
            if currency is not None and value is not None:
                by_currency[currency].append(value)
        answers.append(
            MeasureValue(
                currencies=tuple(
                    CurrencyValue(
                        currency=currency, value=float(_apply(fn, values) or 0)
                    )
                    for currency, values in sorted(by_currency.items())
                )
            )
        )
    return answers


def _grouped_value(node: Node, group: ResolvedGroup) -> object:
    """What names the node's group: its field's value, or one part of a place."""
    source = next((s for s in group.sources if node.type in s.types), None)
    raw = node.attributes.get(source.key) if source is not None else None
    if not group.group.part:
        return raw
    return raw.get(group.group.part) if isinstance(raw, Mapping) else None


def group_members(
    node: Node, group: ResolvedGroup, neighbours: Neighbours | None = None
) -> list[tuple[str | None, str | None]]:
    """The (key, label) of each group a node is in; one unset group for none."""
    unset: list[tuple[str | None, str | None]] = [(None, None)]
    if group.group.by == "related":
        chosen, info = group.group, group.related
        assert info is not None
        assert chosen.direction is not None
        found: dict[str, str] = {}
        for edge, far in neighbours(node) if neighbours is not None else ():
            if info.counts(
                edge.type,
                chosen.direction,
                at_source=edge.source_id == node.id,
                at_target=edge.target_id == node.id,
            ):
                found.setdefault(str(far.id), far.name)
        return list(found.items()) or unset
    if group.group.by == "type":
        return [(node.type, None)]
    if group.group.by == "tag":
        return [(tag, None) for tag in dict.fromkeys(node.tags)] or unset
    raw = _grouped_value(node, group)
    if group.kind == "multichoice":
        held = [v for v in raw if isinstance(v, str)] if isinstance(raw, list) else []
        return [(v, None) for v in dict.fromkeys(held)] or unset
    if group.kind == "boolean":
        return [(str(raw).lower() if isinstance(raw, bool) else None, None)]
    return [(raw if isinstance(raw, str) else None, None)]


def _group_measures(
    found: Sequence[Node],
    measures: Sequence[ResolvedMeasure],
    edges_of: Callable[[Node], Iterable[Edge]] | None,
) -> tuple[MeasureValue, ...]:
    """One value per measure: items for most, the connections touching them for some."""
    touching: dict[uuid.UUID, Edge] = {}
    if edges_of is not None and any(m.measure.on_connections for m in measures):
        touching = _touching(found, edges_of)
    return tuple(
        measure_values(touching.values() if m.measure.on_connections else found, [m])[0]
        for m in measures
    )


def _touching(
    nodes: Iterable[Node], edges_of: Callable[[Node], Iterable[Edge]]
) -> dict[uuid.UUID, Edge]:
    """The connections touching any of the nodes, each once."""
    found: dict[uuid.UUID, Edge] = {}
    for node in nodes:
        for edge in edges_of(node):
            found[edge.id] = edge
    return found


def _by_connection_type(
    nodes: Iterable[Node],
    edges_of: Callable[[Node], Iterable[Edge]] | None,
) -> dict[str, list[Edge]]:
    """The connections touching the nodes, listed under their type."""
    listed: dict[str, list[Edge]] = defaultdict(list)
    if edges_of is None:
        return listed
    for edge in _touching(nodes, edges_of).values():
        listed[str(edge.type)].append(edge)
    return listed


def _of_connections(
    edges: Sequence[Edge], measures: Sequence[ResolvedMeasure]
) -> tuple[MeasureValue, ...]:
    """One value per measure, each over the connections."""
    return tuple(measure_values(edges, [m])[0] for m in measures)


def group_values(
    nodes: Iterable[Node],
    group: ResolvedGroup,
    measures: Sequence[ResolvedMeasure],
    neighbours: Neighbours | None = None,
    edges_of: Callable[[Node], Iterable[Edge]] | None = None,
) -> list[GroupValue]:
    """Each group's size and one value per measure, over the nodes in it.

    A measure of connections reads those touching the nodes, each once.
    """
    if group.group.by == "connection":
        return [
            GroupValue(
                key=slug,
                label=None,
                count=len(edges),
                values=_of_connections(edges, measures),
            )
            for slug, edges in _by_connection_type(nodes, edges_of).items()
        ]
    members: dict[str | None, list[Node]] = defaultdict(list)
    labels: dict[str | None, str | None] = {}
    for node in nodes:
        for key, label in group_members(node, group, neighbours):
            members[key].append(node)
            labels[key] = label
    return [
        GroupValue(
            key=key,
            label=labels[key],
            count=len(found),
            values=_group_measures(found, measures, edges_of),
        )
        for key, found in members.items()
    ]


def outside_group_values(
    nodes: Iterable[Node],
    group: ResolvedGroup,
    measures: Sequence[ResolvedMeasure],
    shown: Collection[str | None],
    neighbours: Neighbours | None = None,
    edges_of: Callable[[Node], Iterable[Edge]] | None = None,
) -> GroupValue:
    """The nodes in a group that is not shown, each counted once."""
    if group.group.by == "connection":
        left = [
            edge
            for slug, edges in _by_connection_type(nodes, edges_of).items()
            if slug not in shown
            for edge in edges
        ]
        return GroupValue(
            key=None, count=len(left), values=_of_connections(left, measures)
        )
    found = [
        node
        for node in nodes
        if any(key not in shown for key, _ in group_members(node, group, neighbours))
    ]
    return GroupValue(
        key=None, count=len(found), values=_group_measures(found, measures, edges_of)
    )
