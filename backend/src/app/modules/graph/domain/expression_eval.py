"""The reference evaluator: the value an expression gives for one item.

The SQL compiler must give the same value for every case; the parity tests run both.
`today` is a parameter so the domain never reads a clock.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Final

from app.modules.graph.domain.expression import (
    Expression,
    FieldRef,
    Literal,
    Node,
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

_DAY_DASHES: Final = 2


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
) -> Outcome:
    """Return what `expression` gives for an item holding `values`, by field key."""
    return _evaluate(expression.root, values, today, functions)


def _evaluate(
    node: Node,
    values: Mapping[str, Value | None],
    today: date,
    functions: Mapping[str, Function],
) -> Outcome:
    if isinstance(node, Literal):
        return Outcome(value=_literal(node))
    if isinstance(node, FieldRef):
        return Outcome(value=values.get(node.key))
    function = functions[node.function]
    args = [_evaluate(arg, values, today, functions) for arg in node.args]
    approximate = any(arg.approximate for arg in args)
    given = tuple(arg.value for arg in args)
    if function.signature.propagates_missing and any(v is None for v in given):
        return Outcome(value=None, approximate=approximate)
    result = function.run(tuple(v for v in given if v is not None), today)
    if isinstance(result, Approximately):
        return Outcome(value=result.value, approximate=True)
    return Outcome(value=result, approximate=approximate and result is not None)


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
    if isinstance(raw, bool) or not isinstance(raw, int | float | str | Decimal):
        return None
    try:
        number = Decimal(str(raw))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _date(raw: object) -> date | None:
    if not isinstance(raw, str) or raw.count("-") != _DAY_DASHES:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _partial(raw: object) -> DateParts | None:
    if not isinstance(raw, str):
        return None
    pieces = raw.split("-")
    try:
        numbers = [int(piece) for piece in pieces]
    except ValueError:
        return None
    year, month, day = (*numbers, None, None)[:3]
    if not 1 <= len(numbers) <= 3 or year is None:
        return None
    return DateParts(year, month, day)


def _money(raw: object) -> Money | None:
    if not isinstance(raw, Mapping):
        return None
    currency, amount = raw.get("currency"), _decimal(raw.get("value"))
    if not isinstance(currency, str) or amount is None:
        return None
    return Money(amount=amount, currency=currency)
