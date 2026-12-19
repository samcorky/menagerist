"""An expression gives the same value in Python and in Postgres.

The Python evaluator is the reference. Each case runs through both: the fields are
bound as JSONB, so no rows are needed. Values of the wrong shape (a number written as
text, a day that is not a real one) are left out by both.
"""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import literal, select
from sqlalchemy.dialects.postgresql import JSONB

from app.modules.graph.adapters.persistence.expression_sql import compile_expression
from app.modules.graph.domain.expression import ValueType, check_types, parse_expression
from app.modules.graph.domain.expression_eval import evaluate, read_value
from app.modules.graph.domain.expression_functions import FUNCTIONS, SIGNATURES, Money
from app.shared_kernel.dates import DateParts

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

TODAY = date(2026, 6, 15)
KINDS = {
    "born": ValueType.PARTIAL_DATE,
    "met": ValueType.DATE,
    "later": ValueType.DATE,
    "size": ValueType.NUMBER,
    "name": ValueType.TEXT,
    "price": ValueType.MONEY,
    "cost": ValueType.MONEY,
}


def _field(key: str) -> dict[str, Any]:
    return {"op": "field", "key": key}


def _call(fn: str, *args: object) -> dict[str, Any]:
    return {"op": "call", "fn": fn, "args": list(args)}


def _num(value: float) -> dict[str, Any]:
    return {"op": "literal", "type": "number", "value": value}


def _gbp(value: object) -> dict[str, Any]:
    return {"currency": "GBP", "value": value}


CASES: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
    *[
        (f"age of {born}", _call("age", _field("born")), {"born": born})
        for born in (
            "1990-06-15",
            "1990-06-16",
            "1990-06-14",
            "1990-07-01",
            "1990-05",
            "1990-06",
            "1990-07",
            "1990",
            "2026",
            "2027",
            "2026-06-15",
            "2026-12-31",
            "1990-02-29",
            "2000-02-29",
            "1990-13",
            "1990-02-30",
            "1990-00",
            "90",
            "x",
            5,
            None,
        )
    ],
    ("age of a date field", _call("age", _field("met")), {"met": "2000-06-15"}),
    *[
        (f"{fn} of {born}", _call(fn, _field("born")), {"born": born})
        for fn in ("year", "month", "day", "is_anniversary_today")
        for born in ("1990-06-15", "1990-06-16", "1990-04", "1990", "1990-02-30", None)
    ],
    ("a date that is not real", _call("year", _field("met")), {"met": "2026-02-30"}),
    ("a date in the year 0", _call("year", _field("met")), {"met": "0000-01-01"}),
    ("a date written in weeks", _call("year", _field("met")), {"met": "2026-W05-1"}),
    ("a leap day", _call("day", _field("met")), {"met": "2024-02-29"}),
    ("not a leap day", _call("day", _field("met")), {"met": "2025-02-29"}),
    (
        "days between",
        _call("days_between", _field("met"), _field("met")),
        {"met": "2026-03-04"},
    ),
    (
        "days between two dates",
        _call("days_between", _field("met"), _field("later")),
        {"met": "2026-01-01", "later": "2026-01-31"},
    ),
    (
        "days between with a date that is not real",
        _call("days_between", _field("met"), _field("later")),
        {"met": "2026-01-01", "later": "2026-02-30"},
    ),
    *[
        (f"{fn} with {size!r}", _call(fn, _field("size"), _num(3)), {"size": size})
        for fn in ("add", "subtract", "multiply", "divide")
        for size in (7, 2.5, -4, 0, "7", True, None, [1])
    ],
    *[
        (f"divide {a} by {b}", _call("divide", _num(a), _num(b)), {})
        for a, b in ((1, 3), (2, 3), (-1, 3), (1, 0), (0, 5), (10, 4), (1, 7))
    ],
    *[
        (f"round {value}", _call("round", _num(value)), {})
        for value in (2.5, -2.5, 2.4, -2.4, 0.5, 1e20)
    ],
    ("round a field", _call("round", _field("size")), {"size": 3.7}),
    ("a large sum", _call("add", _field("size"), _num(1)), {"size": 1e300}),
    (
        "a large product",
        _call("multiply", _field("size"), _field("size")),
        {"size": 1e300},
    ),
    ("a small sum", _call("add", _field("size"), _num(1e300)), {"size": 1e-300}),
    (
        "concat",
        _call(
            "concat", _field("name"), {"op": "literal", "type": "text", "value": "!"}
        ),
        {"name": "ab"},
    ),
    (
        "concat with a missing name",
        _call(
            "concat", _field("name"), {"op": "literal", "type": "text", "value": "!"}
        ),
        {},
    ),
    ("length", _call("length", _field("name")), {"name": "héllo ✓"}),
    ("length of a number", _call("length", _field("name")), {"name": 5}),
    ("no field", _call("add", _field("size"), _num(1)), {}),
    (
        "add money",
        _call("add_money", _field("price"), _field("cost")),
        {"price": _gbp(2.5), "cost": _gbp(1)},
    ),
    (
        "add money of two currencies",
        _call("add_money", _field("price"), _field("cost")),
        {"price": _gbp(2.5), "cost": {"currency": "USD", "value": 1}},
    ),
    (
        "add money with no currency",
        _call("add_money", _field("price"), _field("cost")),
        {"price": {"value": 2.5}, "cost": _gbp(1)},
    ),
    (
        "add money with a text amount",
        _call("add_money", _field("price"), _field("cost")),
        {"price": _gbp("2.5"), "cost": _gbp(1)},
    ),
    ("the amount of money", _call("amount", _field("price")), {"price": _gbp(12.25)}),
    ("the amount of a number", _call("amount", _field("price")), {"price": 5}),
    (
        "nested",
        _call("add", _call("age", _field("born")), _call("year", _field("met"))),
        {"born": "1990-01-01", "met": "2020-05-05"},
    ),
]


def _normal(value: object) -> object:
    if isinstance(value, DateParts):
        return value.iso()
    if isinstance(value, Money):
        return (value.amount, value.currency)
    return value


@pytest.mark.parametrize(
    ("node", "fields"),
    [pytest.param(node, fields, id=name) for name, node, fields in CASES],
)
async def test_both_give_the_same_value(
    db_session: AsyncSession, node: dict[str, Any], fields: dict[str, Any]
) -> None:
    """The value Postgres works out is the one the reference gives."""
    expression = parse_expression({"v": 1, "expr": node})
    check_types(expression, fields=KINDS, functions=SIGNATURES)
    expected = evaluate(
        expression,
        values={key: read_value(KINDS[key], raw) for key, raw in fields.items()},
        today=TODAY,
    ).value
    compiled = compile_expression(
        expression,
        fields={
            key: (kind, literal(fields[key], JSONB))
            for key, kind in KINDS.items()
            if key in fields
        },
        today=TODAY,
    )
    columns = [compiled.value] + (
        [compiled.currency] if compiled.currency is not None else []
    )

    row = (await db_session.execute(select(*columns))).one()

    got: Any = row[0]
    if compiled.type is ValueType.MONEY:
        got = None if got is None else (Decimal(got), row[1])
    elif compiled.type is ValueType.NUMBER and got is not None:
        got = Decimal(got)
    assert got == _normal(expected)


def test_every_function_lets_a_missing_argument_through() -> None:
    """The SQL forms rely on NULL passing through, so none may opt out."""
    assert all(function.signature.propagates_missing for function in FUNCTIONS.values())
