"""The reference evaluator and the functions it runs."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.modules.graph.domain.expression import (
    Expression,
    ValueType,
    check_types,
    parse_expression,
)
from app.modules.graph.domain.expression_eval import evaluate, read_value
from app.modules.graph.domain.expression_functions import (
    FUNCTIONS,
    SIGNATURES,
    Money,
    Value,
)
from app.shared_kernel.dates import DateParts

pytestmark = pytest.mark.fast

TODAY = date(2026, 6, 15)


def _field(key: str) -> dict[str, Any]:
    return {"op": "field", "key": key}


def _call(fn: str, *args: object) -> dict[str, Any]:
    return {"op": "call", "fn": fn, "args": list(args)}


def _num(value: float) -> dict[str, Any]:
    return {"op": "literal", "type": "number", "value": value}


def _expr(node: object) -> Expression:
    return parse_expression({"v": 1, "expr": node})


def _run(node: object, **values: Value | None) -> tuple[Value | None, bool]:
    outcome = evaluate(_expr(node), values=values, today=TODAY)
    return outcome.value, outcome.approximate


@pytest.mark.parametrize(
    ("born", "age", "approximate"),
    [
        ("1990-06-15", 36, False),
        ("1990-06-16", 35, False),
        ("1990-06-14", 36, False),
        ("1990-07-01", 35, False),
        ("1990-05", 36, True),
        ("1990-06", 36, True),
        ("1990-07", 35, True),
        ("1990", 36, True),
        ("2026", 0, True),
    ],
)
def test_age_is_whole_years_and_approximate_until_the_day_is_written(
    born: str, age: int, approximate: bool
) -> None:
    """Age counts birthdays passed and says when the day was not written."""
    value = read_value(ValueType.PARTIAL_DATE, born)

    assert _run(_call("age", _field("born")), born=value) == (
        Decimal(age),
        approximate,
    )


def test_an_age_before_birth_is_missing() -> None:
    """Nobody has a negative age."""
    value = read_value(ValueType.PARTIAL_DATE, "2027")

    assert _run(_call("age", _field("born")), born=value) == (None, False)


def test_a_missing_input_gives_a_missing_result() -> None:
    """A field the item leaves empty makes the call missing, not zero."""
    assert _run(_call("add", _field("a"), _num(1)), a=None) == (None, False)


def test_a_missing_input_that_is_not_in_values_is_missing() -> None:
    """A field the item has no value for is missing."""
    assert _run(_call("add", _field("a"), _num(1))) == (None, False)


def test_date_parts_are_missing_where_the_date_does_not_hold_them() -> None:
    """A year and month has no day."""
    born = read_value(ValueType.PARTIAL_DATE, "1990-04")

    assert _run(_call("year", _field("b")), b=born)[0] == Decimal(1990)
    assert _run(_call("month", _field("b")), b=born)[0] == Decimal(4)
    assert _run(_call("day", _field("b")), b=born)[0] is None
    assert (
        _run(_call("month", _field("b")), b=read_value(ValueType.PARTIAL_DATE, "1990"))[
            0
        ]
        is None
    )
    assert _run(_call("day", _field("b")), b=read_value(ValueType.DATE, "1990-04-09"))[
        0
    ] == Decimal(9)


@pytest.mark.parametrize(
    ("born", "expected"),
    [("1990-06-15", True), ("1990-06-16", False), ("1990-06", None), ("1990", None)],
)
def test_an_anniversary_needs_a_month_and_a_day(
    born: str, expected: bool | None
) -> None:
    """Only a date with a month and day can fall on today."""
    value = read_value(ValueType.PARTIAL_DATE, born)

    assert _run(_call("is_anniversary_today", _field("b")), b=value)[0] is expected


def test_days_between_counts_from_the_first_to_the_second() -> None:
    """A later second date gives a positive count."""
    first = read_value(ValueType.DATE, "2026-01-01")
    second = read_value(ValueType.DATE, "2026-01-31")

    assert _run(_call("days_between", _field("a"), _field("b")), a=first, b=second)[
        0
    ] == Decimal(30)
    assert _run(_call("days_between", _field("b"), _field("a")), a=first, b=second)[
        0
    ] == Decimal(-30)


def test_number_functions() -> None:
    """The arithmetic helpers, with a quotient to six places and no division by zero."""
    assert _run(_call("add", _num(1.5), _num(2)))[0] == Decimal("3.5")
    assert _run(_call("subtract", _num(1), _num(3)))[0] == Decimal(-2)
    assert _run(_call("multiply", _num(1.5), _num(4)))[0] == Decimal("6.0")
    assert _run(_call("divide", _num(1), _num(3)))[0] == Decimal("0.333333")
    assert _run(_call("divide", _num(2), _num(3)))[0] == Decimal("0.666667")
    assert _run(_call("divide", _num(1), _num(0)))[0] is None
    assert _run(_call("round", _num(2.5)))[0] == Decimal(3)
    assert _run(_call("round", _num(-2.5)))[0] == Decimal(-3)


def test_text_functions() -> None:
    """Joining and counting characters."""
    one = {"op": "literal", "type": "text", "value": "ab"}
    two = {"op": "literal", "type": "text", "value": "cde"}

    assert _run(_call("concat", one, two))[0] == "abcde"
    assert _run(_call("length", two))[0] == Decimal(3)


def test_money_is_added_only_within_one_currency() -> None:
    """Pounds and dollars are never added, and the amount is read out."""
    gbp = read_value(ValueType.MONEY, {"currency": "GBP", "value": 2.5})
    gbp_more = read_value(ValueType.MONEY, {"currency": "GBP", "value": 1})
    usd = read_value(ValueType.MONEY, {"currency": "USD", "value": 1})
    add = _call("add_money", _field("a"), _field("b"))

    assert _run(add, a=gbp, b=gbp_more)[0] == Money(
        amount=Decimal("3.5"), currency="GBP"
    )
    assert _run(add, a=gbp, b=usd)[0] is None
    assert _run(_call("amount", _field("a")), a=gbp)[0] == Decimal("2.5")


def test_an_approximate_input_makes_a_present_result_approximate() -> None:
    """Working from an approximate age stays approximate."""
    born = read_value(ValueType.PARTIAL_DATE, "1990")
    node = _call("add", _call("age", _field("b")), _num(1))

    assert _run(node, b=born) == (Decimal(37), True)


def test_an_approximate_input_with_a_missing_result_is_not_approximate() -> None:
    """There is nothing to mark when there is no value."""
    born = read_value(ValueType.PARTIAL_DATE, "1990")
    node = _call("divide", _call("age", _field("b")), _num(0))

    assert _run(node, b=born) == (None, False)


def test_a_function_that_takes_missing_values_is_run_with_them_dropped() -> None:
    """A function that does not propagate missing decides for itself."""
    from dataclasses import replace

    from app.modules.graph.domain.expression_functions import Function

    keeps = Function(
        signature=replace(SIGNATURES["add"], propagates_missing=False),
        run=lambda args, _today: Decimal(len(args)),
    )
    outcome = evaluate(
        _expr(_call("add", _field("a"), _num(1))),
        values={"a": None},
        today=TODAY,
        functions={"add": keeps},
    )

    assert outcome.value == Decimal(1)


@pytest.mark.parametrize(
    ("kind", "raw", "expected"),
    [
        (ValueType.NUMBER, 3, Decimal(3)),
        (ValueType.NUMBER, 2.5, Decimal("2.5")),
        (ValueType.NUMBER, "x", None),
        (ValueType.NUMBER, True, None),
        (ValueType.NUMBER, float("inf"), None),
        (ValueType.NUMBER, None, None),
        (ValueType.TEXT, "a", "a"),
        (ValueType.TEXT, 1, None),
        (ValueType.BOOLEAN, False, False),
        (ValueType.BOOLEAN, 0, None),
        (ValueType.DATE, "2026-02-03", date(2026, 2, 3)),
        (ValueType.DATE, "2026-02", None),
        (ValueType.DATE, "2026-02-30", None),
        (ValueType.DATE, 5, None),
        (ValueType.PARTIAL_DATE, "2026", DateParts(2026, None, None)),
        (ValueType.PARTIAL_DATE, "2026-02", DateParts(2026, 2, None)),
        (ValueType.PARTIAL_DATE, "2026-02-03", DateParts(2026, 2, 3)),
        (ValueType.PARTIAL_DATE, "x", None),
        (ValueType.PARTIAL_DATE, "1-2-3-4", None),
        (ValueType.PARTIAL_DATE, 5, None),
        (
            ValueType.MONEY,
            {"currency": "GBP", "value": 1},
            Money(amount=Decimal(1), currency="GBP"),
        ),
        (ValueType.MONEY, {"currency": 1, "value": 1}, None),
        (ValueType.MONEY, {"currency": "GBP"}, None),
        (ValueType.MONEY, "1", None),
    ],
)
def test_a_stored_value_is_read_as_its_type_or_not_at_all(
    kind: ValueType, raw: object, expected: Value | None
) -> None:
    """A value of the wrong shape reads as missing."""
    assert read_value(kind, raw) == expected


def test_literals_of_every_type_are_evaluated() -> None:
    """Each literal type gives its value."""
    values: list[tuple[str, Any, Value]] = [
        ("number", 2, Decimal(2)),
        ("text", "x", "x"),
        ("boolean", True, True),
        ("date", "2026-01-02", date(2026, 1, 2)),
        ("partialdate", "2026-01", DateParts(2026, 1, None)),
    ]
    for kind, raw, expected in values:
        node = {"op": "literal", "type": kind, "value": raw}
        assert _run(node)[0] == expected


def test_every_function_in_the_registry_checks_and_has_its_name() -> None:
    """Each signature is keyed by its own name and gives a type."""
    for name, function in FUNCTIONS.items():
        assert function.signature.name == name
        assert SIGNATURES[name] is function.signature
    expression = _expr(_call("age", _field("b")))

    assert (
        check_types(
            expression, fields={"b": ValueType.PARTIAL_DATE}, functions=SIGNATURES
        )
        == ValueType.NUMBER
    )
