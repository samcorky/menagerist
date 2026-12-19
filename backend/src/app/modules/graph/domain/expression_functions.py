"""The functions an expression may call, and what each does with its values.

This is the reference: the Python evaluator runs these, and the SQL compiler must give
the same answer for every case (the parity tests run both). A function receives its
arguments already read into values (see `Value`) and none is missing, unless its
signature says it takes missing values itself. It gives a value, or None when there
is none to give (a month the date does not hold, a division by zero), or an
`Approximately` when the value is only as exact as its inputs.

Numbers are `Decimal`, so a total or a quotient is the same here and in the database.
Money is an amount with its currency and is never mixed across currencies.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Final

from app.modules.graph.domain.expression import Signature, ValueType
from app.shared_kernel.dates import DateParts

# Quotients are given to this many decimal places, in Python and in SQL.
PLACES: Final = 6
_QUANTUM: Final = Decimal(1).scaleb(-PLACES)
# Wide enough that a sum of any two numbers a JSON float can hold is exact, as SQL's
# numeric is, where the default 28 digits would round it.
_CONTEXT: Final = Context(prec=1000, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, kw_only=True)
class Money:
    """An amount in one currency."""

    amount: Decimal
    currency: str


type Value = Decimal | str | bool | date | DateParts | Money


@dataclass(frozen=True, kw_only=True)
class Approximately:
    """A value that is only as exact as the inputs it was worked out from."""

    value: Value


type Result = Value | Approximately | None
type Implementation = Callable[[tuple[Value, ...], date], Result]


@dataclass(frozen=True, kw_only=True)
class Function:
    """A function's signature and what it does."""

    signature: Signature
    run: Implementation


def _num(value: Value) -> Decimal:
    assert isinstance(value, Decimal)
    return value


def _parts(value: Value) -> DateParts:
    if isinstance(value, date):
        return DateParts(value.year, value.month, value.day)
    assert isinstance(value, DateParts)
    return value


def _money(value: Value) -> Money:
    assert isinstance(value, Money)
    return value


def _text(value: Value) -> str:
    assert isinstance(value, str)
    return value


def _year(args: tuple[Value, ...], _today: date) -> Result:
    return Decimal(_parts(args[0]).year)


def _month(args: tuple[Value, ...], _today: date) -> Result:
    month = _parts(args[0]).month
    return None if month is None else Decimal(month)


def _day(args: tuple[Value, ...], _today: date) -> Result:
    day = _parts(args[0]).day
    return None if day is None else Decimal(day)


def _age(args: tuple[Value, ...], today: date) -> Result:
    """Whole years since the date; approximate while the day is not written."""
    born = _parts(args[0])
    if born.year > today.year:
        return None
    years = today.year - born.year
    if born.month is not None and (today.month, today.day) < (
        born.month,
        born.day or 1,
    ):
        years -= 1
    age = Decimal(years)
    return age if born.day is not None else Approximately(value=age)


def _is_anniversary_today(args: tuple[Value, ...], today: date) -> Result:
    born = _parts(args[0])
    if born.month is None or born.day is None:
        return None
    return (born.month, born.day) == (today.month, today.day)


def _days_between(args: tuple[Value, ...], _today: date) -> Result:
    first, second = _parts(args[0]), _parts(args[1])
    return Decimal(
        (
            date(second.year, second.month or 1, second.day or 1)
            - date(first.year, first.month or 1, first.day or 1)
        ).days
    )


def _add(args: tuple[Value, ...], _today: date) -> Result:
    return _CONTEXT.add(_num(args[0]), _num(args[1]))


def _subtract(args: tuple[Value, ...], _today: date) -> Result:
    return _CONTEXT.subtract(_num(args[0]), _num(args[1]))


def _multiply(args: tuple[Value, ...], _today: date) -> Result:
    return _CONTEXT.multiply(_num(args[0]), _num(args[1]))


def _divide(args: tuple[Value, ...], _today: date) -> Result:
    divisor = _num(args[1])
    if divisor == 0:
        return None
    return _CONTEXT.divide(_num(args[0]), divisor).quantize(_QUANTUM, context=_CONTEXT)


def _round(args: tuple[Value, ...], _today: date) -> Result:
    return _num(args[0]).quantize(Decimal(1), context=_CONTEXT)


def _concat(args: tuple[Value, ...], _today: date) -> Result:
    return _text(args[0]) + _text(args[1])


def _length(args: tuple[Value, ...], _today: date) -> Result:
    return Decimal(len(_text(args[0])))


def _add_money(args: tuple[Value, ...], _today: date) -> Result:
    first, second = _money(args[0]), _money(args[1])
    if first.currency != second.currency:
        return None
    return Money(
        amount=_CONTEXT.add(first.amount, second.amount), currency=first.currency
    )


def _amount(args: tuple[Value, ...], _today: date) -> Result:
    return _money(args[0]).amount


def _function(
    name: str, params: tuple[ValueType, ...], result: ValueType, run: Implementation
) -> tuple[str, Function]:
    return name, Function(
        signature=Signature(name=name, params=params, result=result), run=run
    )


_N, _T, _D, _P = (
    ValueType.NUMBER,
    ValueType.TEXT,
    ValueType.DATE,
    ValueType.PARTIAL_DATE,
)
FUNCTIONS: Final[Mapping[str, Function]] = dict(
    [
        _function("year", (_P,), _N, _year),
        _function("month", (_P,), _N, _month),
        _function("day", (_P,), _N, _day),
        _function("age", (_P,), _N, _age),
        _function(
            "is_anniversary_today", (_P,), ValueType.BOOLEAN, _is_anniversary_today
        ),
        _function("days_between", (_D, _D), _N, _days_between),
        _function("add", (_N, _N), _N, _add),
        _function("subtract", (_N, _N), _N, _subtract),
        _function("multiply", (_N, _N), _N, _multiply),
        _function("divide", (_N, _N), _N, _divide),
        _function("round", (_N,), _N, _round),
        _function("concat", (_T, _T), _T, _concat),
        _function("length", (_T,), _N, _length),
        _function(
            "add_money", (ValueType.MONEY, ValueType.MONEY), ValueType.MONEY, _add_money
        ),
        _function("amount", (ValueType.MONEY,), _N, _amount),
    ]
)
SIGNATURES: Final[Mapping[str, Signature]] = {
    name: function.signature for name, function in FUNCTIONS.items()
}
