"""Compile an expression to SQL: the same value as `expression_eval.py` gives.

The Python evaluator is the reference: every case in `test_expression_parity.py` runs
through both. Rules that keep them the same:

* a missing value is NULL, and every function here lets NULL through, so a missing
  input gives a missing result (the registry's functions all do; a test fails if one
  is added that does not, until it has a form here);
* every cast sits inside a CASE that has checked the JSON type and the shape first,
  so a value of the wrong kind yields NULL instead of an error;
* a date is checked for being a real day before it is built, as Python's is;
* a partial date is held as the text `YYYY`, `YYYY-MM` or `YYYY-MM-DD`.

An approximate mark is only for showing a value, so SQL does not carry it.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    Boolean,
    Date,
    Integer,
    Numeric,
    Text,
    case,
    cast,
    func,
    literal,
    literal_column,
    null,
)
from sqlalchemy.sql.elements import ColumnElement

from app.modules.graph.domain.expression import (
    Expression,
    FieldRef,
    Literal,
    Node,
    Related,
    ValueType,
)
from app.modules.graph.domain.expression_functions import FUNCTIONS, PLACES
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

type _Expr = ColumnElement[Any]

_FULL_DATE: Final = "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
# The length of a text holding a year and month, and of one holding a whole date.
_MONTH_LENGTH: Final = 7
_DAY_LENGTH: Final = 10


@dataclass(frozen=True, kw_only=True)
class Sql:
    """A compiled value: NULL when missing, with the currency beside an amount."""

    value: _Expr
    type: ValueType
    currency: _Expr | None = None


def compile_expression(
    expression: Expression,
    *,
    fields: Mapping[str, tuple[ValueType, _Expr]],
    today: date,
    related: Callable[[Related], _Expr] | None = None,
) -> Sql:
    """Return the SQL for `expression`.

    Args:
        expression: a tree that passed `check_types`.
        fields: for each field key, its type and the JSONB expression holding its
            value (`NodeModel.attributes[key]`); a key not here reads as missing.
        today: the date `age` and the anniversary count from.
        related: the SQL for what a related step gives (a number, correlated to the
            item); without it a related step reads as missing.
    """
    return _compile(expression.root, fields, literal(today, Date), related)


def _compile(
    node: Node,
    fields: Mapping[str, tuple[ValueType, _Expr]],
    today: _Expr,
    related: Callable[[Related], _Expr] | None,
) -> Sql:
    if isinstance(node, Literal):
        return _literal(node)
    if isinstance(node, Related):
        value = null() if related is None else related(node)
        return Sql(value=value, type=node.type)
    if isinstance(node, FieldRef):
        if node.key not in fields:
            return Sql(value=null(), type=ValueType.TEXT)
        kind, j = fields[node.key]
        return _field(kind, j)
    function = FUNCTIONS[node.function]
    args = [
        _as(expected, _compile(arg, fields, today, related))
        for arg, expected in zip(node.args, function.signature.params, strict=True)
    ]
    return _FORMS[node.function](args, today)


def typed_field(kind: ValueType, j: _Expr) -> Sql:
    """A stored field `j` read as `kind`; NULL where it holds another shape."""
    return _field(kind, j)


def _as(expected: ValueType, given: Sql) -> Sql:
    """`given` as the type a function asks for: a date is a partial date as text."""
    if expected is ValueType.PARTIAL_DATE and given.type is ValueType.DATE:
        return Sql(value=cast(given.value, Text), type=expected)
    return given


def _literal(node: Literal) -> Sql:
    match node.type:
        case ValueType.NUMBER:
            return Sql(value=literal(Decimal(str(node.value)), Numeric), type=node.type)
        case ValueType.DATE:
            return Sql(
                value=literal(date.fromisoformat(str(node.value)), Date), type=node.type
            )
        case ValueType.BOOLEAN:
            return Sql(value=literal(bool(node.value), Boolean), type=node.type)
        case _:
            return Sql(value=literal(str(node.value), Text), type=node.type)


def _is_type(j: _Expr, json_type: str) -> _Expr:
    return func.jsonb_typeof(j) == json_type


def _text_of(j: _Expr) -> _Expr:
    return case(
        (_is_type(j, "string"), j.op("#>>", return_type=Text)(literal_column("'{}'")))
    )


def _field(kind: ValueType, j: _Expr) -> Sql:
    match kind:
        case ValueType.NUMBER:
            return Sql(value=_number(j), type=kind)
        case ValueType.BOOLEAN:
            return Sql(
                value=case((_is_type(j, "boolean"), cast(j, Boolean))), type=kind
            )
        case ValueType.DATE:
            return Sql(value=_date(_text_of(j)), type=kind)
        case ValueType.PARTIAL_DATE:
            return Sql(value=_partial(_text_of(j)), type=kind)
        case ValueType.MONEY:
            amount = _number(j.op("->")(literal("value", Text)))
            currency = case(
                (
                    _is_type(j, "object"),
                    _text_of(j.op("->")(literal("currency", Text))),
                )
            )
            return Sql(
                value=case((currency.is_not(None), amount)),
                type=kind,
                currency=case((amount.is_not(None), currency)),
            )
        case _:
            return Sql(value=_text_of(j), type=kind)


def _number(j: _Expr) -> _Expr:
    """A JSON number as an exact decimal, or NULL when it is anything else."""
    return case((_is_type(j, "number"), cast(j, Numeric)))


def _date(text: _Expr) -> _Expr:
    """A date from `YYYY-MM-DD` text, or NULL when it is not a real day."""
    year = cast(func.substr(text, 1, 4), Integer)
    month = cast(func.substr(text, 6, 2), Integer)
    day = cast(func.substr(text, 9, 2), Integer)
    first = func.make_date(year, month, 1)
    last = func.extract("day", first + func.make_interval(0, 1, 0, -1))
    real = case(
        (
            text.op("~")(_FULL_DATE),
            case(
                (
                    (year >= 1) & (month >= 1) & (month <= 12),
                    (day >= 1) & (day <= last),
                ),
                else_=False,
            ),
        ),
        else_=False,
    )
    return case((real, func.make_date(year, month, day)))


def _partial(text: _Expr) -> _Expr:
    """`YYYY`, `YYYY-MM` or `YYYY-MM-DD` text that is a real date, else NULL."""
    whole = func.length(text) == _DAY_LENGTH
    shaped = text.op("~")(PARTIAL_DATE_PATTERN)
    return case(
        (shaped, case((whole, case((_date(text).is_not(None), text))), else_=text))
    )


def _month_of(text: _Expr) -> _Expr:
    return case(
        (func.length(text) >= _MONTH_LENGTH, cast(func.substr(text, 6, 2), Numeric))
    )


def _day_of(text: _Expr) -> _Expr:
    return case(
        (func.length(text) == _DAY_LENGTH, cast(func.substr(text, 9, 2), Numeric))
    )


def _year_of(text: _Expr) -> _Expr:
    return cast(func.substr(text, 1, 4), Numeric)


def _simple(
    result: ValueType, build: Callable[..., _Expr]
) -> Callable[[Sequence[Sql], _Expr], Sql]:
    return lambda args, _today: Sql(
        value=build(*(arg.value for arg in args)), type=result
    )


def _age(args: Sequence[Sql], today: _Expr) -> Sql:
    born = args[0].value
    today_year = func.extract("year", today)
    today_md = func.extract("month", today) * 100 + func.extract("day", today)
    born_md = _month_of(born) * 100 + func.coalesce(_day_of(born), 1)
    years = today_year - _year_of(born) - case((today_md < born_md, 1), else_=0)
    return Sql(value=case((_year_of(born) <= today_year, years)), type=ValueType.NUMBER)


def _anniversary(args: Sequence[Sql], today: _Expr) -> Sql:
    born = args[0].value
    same = (_month_of(born) == func.extract("month", today)) & (
        _day_of(born) == func.extract("day", today)
    )
    return Sql(value=case((_day_of(born).is_not(None), same)), type=ValueType.BOOLEAN)


def _divide(first: _Expr, second: _Expr) -> _Expr:
    return case((second != 0, func.round(first / func.nullif(second, 0), PLACES)))


def _add_money(args: Sequence[Sql], _today: _Expr) -> Sql:
    first, second = args
    one, other = first.currency, second.currency
    assert one is not None
    assert other is not None
    same = one == other
    return Sql(
        value=case((same, first.value + second.value)),
        type=ValueType.MONEY,
        currency=case((same, one)),
    )


def _amount(args: Sequence[Sql], _today: _Expr) -> Sql:
    return Sql(value=args[0].value, type=ValueType.NUMBER)


_FORMS: Final[Mapping[str, Callable[[Sequence[Sql], _Expr], Sql]]] = {
    "year": _simple(ValueType.NUMBER, _year_of),
    "month": _simple(ValueType.NUMBER, _month_of),
    "day": _simple(ValueType.NUMBER, _day_of),
    "age": _age,
    "is_anniversary_today": _anniversary,
    "days_between": _simple(
        ValueType.NUMBER, lambda first, second: cast(second - first, Numeric)
    ),
    "add": _simple(ValueType.NUMBER, lambda a, b: a + b),
    "subtract": _simple(ValueType.NUMBER, lambda a, b: a - b),
    "multiply": _simple(ValueType.NUMBER, lambda a, b: a * b),
    "divide": _simple(ValueType.NUMBER, _divide),
    "round": _simple(ValueType.NUMBER, func.round),
    "concat": _simple(ValueType.TEXT, lambda a, b: a.op("||")(b)),
    "length": _simple(ValueType.NUMBER, func.char_length),
    "add_money": _add_money,
    "amount": _amount,
}
