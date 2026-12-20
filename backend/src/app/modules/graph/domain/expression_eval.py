"""The reference evaluator: the value an expression gives for one item.

The SQL compiler must give the same value for every case; the parity tests run both.
`today` is a parameter so the domain never reads a clock.
"""

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final

from app.modules.graph.domain.expression import (
    Expression,
    FieldRef,
    Literal,
    Node,
    Related,
    ValueType,
)
from app.modules.graph.domain.expression_functions import (
    FUNCTIONS,
    Approximately,
    Function,
    Money,
    Value,
)
from app.shared_kernel.dates import DateParts
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

_FULL_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PARTIAL_DATE: Final = re.compile(PARTIAL_DATE_PATTERN)


@dataclass(frozen=True, kw_only=True)
class Outcome:
    """What an expression gives: a value, or None when there is none."""

    value: Value | None
    # True when the value is only as exact as inputs that were partly written.
    approximate: bool = False


def read_value(kind: ValueType, raw: object) -> Value | None:
    """Return the value a stored field value `raw` of `kind` holds, or None."""
    match kind:
        case ValueType.NUMBER:
            return _decimal(raw)
        case ValueType.TEXT:
            return raw if isinstance(raw, str) else None
        case ValueType.BOOLEAN:
            return raw if isinstance(raw, bool) else None
        case ValueType.DATE:
            return _date(raw)
        case ValueType.PARTIAL_DATE:
            return _partial(raw)
        case _:
            return _money(raw)


def evaluate(
    expression: Expression,
    *,
    values: Mapping[str, Value | None],
    today: date,
    functions: Mapping[str, Function] = FUNCTIONS,
    approximate: Collection[str] = (),
    related: Mapping[Related, Value | None] | None = None,
) -> Outcome:
    """Return what `expression` gives for an item holding `values`, by field key.

    `approximate` names the fields whose values are only as exact as their inputs (a
    computed field that was worked out from partly written ones). `related` holds what
    each related step gives for the item, which only the repository can know.
    """
    return _evaluate(
        expression.root,
        values,
        today,
        functions,
        frozenset(approximate),
        related or {},
    )


def _evaluate(
    node: Node,
    values: Mapping[str, Value | None],
    today: date,
    functions: Mapping[str, Function],
    approximate: frozenset[str],
    related: Mapping[Related, Value | None],
) -> Outcome:
    if isinstance(node, Literal):
        return Outcome(value=_literal(node))
    if isinstance(node, Related):
        return Outcome(value=related.get(node))
    if isinstance(node, FieldRef):
        return Outcome(value=values.get(node.key), approximate=node.key in approximate)
    function = functions[node.function]
    args = [
        _evaluate(arg, values, today, functions, approximate, related)
        for arg in node.args
    ]
    inexact = any(arg.approximate for arg in args)
    given = tuple(arg.value for arg in args)
    if function.signature.propagates_missing and any(v is None for v in given):
        return Outcome(value=None, approximate=inexact)
    result = function.run(tuple(v for v in given if v is not None), today)
    if isinstance(result, Approximately):
        return Outcome(value=result.value, approximate=True)
    return Outcome(value=result, approximate=inexact and result is not None)


def _literal(node: Literal) -> Value:
    value = node.value
    match node.type:
        case ValueType.NUMBER:
            return Decimal(str(value))
        case ValueType.DATE:
            return date.fromisoformat(str(value))
        case ValueType.PARTIAL_DATE:
            parsed = _partial(value)
            assert parsed is not None
            return parsed
        case _:
            return value if isinstance(value, str | bool) else str(value)


def _decimal(raw: object) -> Decimal | None:
    """A JSON number; a number written as text is not one, as in SQL."""
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    number = Decimal(str(raw))
    return number if number.is_finite() else None


def _date(raw: object) -> date | None:
    if not isinstance(raw, str) or not _FULL_DATE.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _partial(raw: object) -> DateParts | None:
    """A year, a year and month or a whole date, as a date in parts."""
    if not isinstance(raw, str) or not _PARTIAL_DATE.fullmatch(raw):
        return None
    if len(raw) == len("2000-01-01") and _date(raw) is None:
        return None
    pieces = [int(piece) for piece in raw.split("-")]
    return DateParts(
        pieces[0],
        pieces[1] if len(pieces) > 1 else None,
        pieces[2] if len(pieces) > 2 else None,
    )


def _money(raw: object) -> Money | None:
    if not isinstance(raw, Mapping):
        return None
    currency, amount = raw.get("currency"), _decimal(raw.get("value"))
    if not isinstance(currency, str) or amount is None:
        return None
    return Money(amount=amount, currency=currency)
