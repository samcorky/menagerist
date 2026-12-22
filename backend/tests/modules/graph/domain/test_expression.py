"""The expression model: its JSON form and its type rules."""

import pytest

from app.modules.graph.domain.expression import (
    Call,
    Expression,
    FieldRef,
    InvalidExpressionError,
    Literal,
    Related,
    Signature,
    ValueType,
    check_types,
    field_keys,
    field_value_type,
    find_cycle,
    fits,
    parse_expression,
    related_steps,
    to_json,
)

pytestmark = pytest.mark.fast

FUNCTIONS = {
    "age": Signature(
        name="age", params=(ValueType.PARTIAL_DATE,), result=ValueType.NUMBER
    ),
    "plus": Signature(
        name="plus",
        params=(ValueType.NUMBER, ValueType.NUMBER),
        result=ValueType.NUMBER,
    ),
    "or_else": Signature(
        name="or_else",
        params=(ValueType.NUMBER, ValueType.NUMBER),
        result=ValueType.NUMBER,
        propagates_missing=False,
    ),
}
FIELDS = {
    "born": ValueType.PARTIAL_DATE,
    "met": ValueType.DATE,
    "price": ValueType.MONEY,
    "size": ValueType.NUMBER,
}


def _wrap(node: object) -> dict[str, object]:
    return {"v": 1, "expr": node}


def _field(key: str) -> dict[str, object]:
    return {"op": "field", "key": key}


def _call(fn: str, *args: object) -> dict[str, object]:
    return {"op": "call", "fn": fn, "args": list(args)}


def _literal(kind: str, value: object) -> dict[str, object]:
    return {"op": "literal", "type": kind, "value": value}


def test_an_expression_round_trips_through_its_json_form() -> None:
    """Parsing then writing gives back the JSON it was given."""
    raw = _wrap(_call("plus", _call("age", _field("born")), _literal("number", 2)))

    expression = parse_expression(raw)

    assert expression == Expression(
        root=Call(
            function="plus",
            args=(
                Call(function="age", args=(FieldRef(key="born"),)),
                Literal(type=ValueType.NUMBER, value=2),
            ),
        )
    )
    assert to_json(expression) == raw


def test_a_call_with_no_args_key_has_no_arguments() -> None:
    """A call with no `args` takes none."""
    expression = parse_expression(_wrap({"op": "call", "fn": "today"}))

    assert expression.root == Call(function="today", args=())


@pytest.mark.parametrize(
    ("raw", "path"),
    [
        ("text", ""),
        ({"v": 2, "expr": _field("a")}, "v"),
        ({"v": 1}, ""),
        ({"v": 1, "expr": _field("a"), "extra": 1}, ""),
        (_wrap("text"), "expr"),
        (_wrap({"op": "other"}), "expr"),
        (_wrap({"op": "field"}), "expr"),
        (_wrap({"op": "field", "key": ""}), "expr"),
        (_wrap({"op": "field", "key": "a" * 201}), "expr"),
        (_wrap({"op": "field", "key": "a", "x": 1}), "expr"),
        (_wrap({"op": "call"}), "expr"),
        (_wrap({"op": "call", "fn": "a", "args": "xy"}), "expr"),
        (_wrap(_call("a", {"op": "field"})), "expr.args[0]"),
        (_wrap(_literal("other", 1)), "expr"),
        (_wrap(_literal("number", True)), "expr"),
        (_wrap(_literal("number", float("inf"))), "expr"),
        (_wrap(_literal("number", "1")), "expr"),
        (_wrap(_literal("text", 1)), "expr"),
        (_wrap(_literal("boolean", 1)), "expr"),
        (_wrap(_literal("date", "2000-01")), "expr"),
        (_wrap(_literal("date", "2000-02-30")), "expr"),
        (_wrap(_literal("date", 5)), "expr"),
        (_wrap(_literal("partialdate", "2000-13")), "expr"),
        (_wrap(_literal("partialdate", "2000-02-30")), "expr"),
        (_wrap(_literal("money", 5)), "expr"),
    ],
)
def test_a_malformed_expression_is_refused_with_its_path(
    raw: object, path: str
) -> None:
    """Each malformed shape is refused, naming where it went wrong."""
    with pytest.raises(InvalidExpressionError) as caught:
        parse_expression(raw)

    assert caught.value.path == path


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("number", 3),
        ("number", 2.5),
        ("text", ""),
        ("boolean", False),
        ("date", "2000-02-29"),
        ("partialdate", "2000"),
        ("partialdate", "2000-02"),
        ("partialdate", "2000-02-29"),
    ],
)
def test_a_literal_of_each_type_is_read(kind: str, value: object) -> None:
    """A literal of every type is read as written."""
    expression = parse_expression(_wrap(_literal(kind, value)))

    assert expression.root == Literal(type=ValueType(kind), value=value)  # type: ignore[arg-type]


def test_nesting_deeper_than_the_limit_is_refused() -> None:
    """A tree nested past the limit is refused."""
    node: dict[str, object] = _field("a")
    for _ in range(10):
        node = _call("f", node)

    with pytest.raises(InvalidExpressionError, match="nests more than 10 deep"):
        parse_expression(_wrap(node))


def test_more_parts_than_the_limit_is_refused() -> None:
    """A tree with more parts than the limit is refused."""
    node = _call("f", *[_field("a")] * 100)

    with pytest.raises(InvalidExpressionError, match="more than 100 parts"):
        parse_expression(_wrap(node))


def test_the_type_of_an_expression_is_its_root() -> None:
    """The type an expression gives is its root's."""
    expression = parse_expression(_wrap(_call("age", _field("born"))))

    assert check_types(expression, fields=FIELDS, functions=FUNCTIONS) == (
        ValueType.NUMBER
    )


def test_a_full_date_is_accepted_where_a_partial_date_is_asked() -> None:
    """A date field may go where a partial date is asked."""
    expression = parse_expression(_wrap(_call("age", _field("met"))))

    assert check_types(expression, fields=FIELDS, functions=FUNCTIONS) == (
        ValueType.NUMBER
    )


def test_a_literal_gives_its_own_type() -> None:
    """A literal is of the type it names."""
    expression = parse_expression(_wrap(_literal("text", "x")))

    assert check_types(expression, fields={}, functions={}) == ValueType.TEXT


@pytest.mark.parametrize(
    ("node", "path", "message"),
    [
        (_field("nope"), "expr", "no field `nope`"),
        (_call("nope"), "expr", "no function `nope`"),
        (_call("age"), "expr", "takes 1 arguments, not 0"),
        (_call("age", _field("born"), _field("born")), "expr", "not 2"),
        (
            _call("plus", _field("size"), _field("born")),
            "expr.args[1]",
            "needs number here, not partialdate",
        ),
        (_call("age", _field("size")), "expr.args[0]", "needs partialdate"),
        (_call("age", _field("nope")), "expr.args[0]", "no field `nope`"),
        (_call("age", _call("nope")), "expr.args[0]", "no function `nope`"),
    ],
)
def test_a_type_that_does_not_fit_says_where(
    node: object, path: str, message: str
) -> None:
    """A wrong name, count or type is refused at the part that is wrong."""
    expression = parse_expression(_wrap(node))

    with pytest.raises(InvalidExpressionError, match=message) as caught:
        check_types(expression, fields=FIELDS, functions=FUNCTIONS)

    assert caught.value.path == path


def test_a_partial_date_is_not_accepted_where_a_full_date_is_asked() -> None:
    """Only a full date fits a partial date, not the other way round."""
    assert not fits(ValueType.DATE, ValueType.PARTIAL_DATE)
    assert fits(ValueType.PARTIAL_DATE, ValueType.DATE)
    assert fits(ValueType.NUMBER, ValueType.NUMBER)
    assert not fits(ValueType.NUMBER, ValueType.TEXT)


def test_a_function_says_whether_a_missing_argument_gives_a_missing_result() -> None:
    """A signature records whether a missing argument gives a missing result."""
    assert FUNCTIONS["plus"].propagates_missing
    assert not FUNCTIONS["or_else"].propagates_missing


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("number", ValueType.NUMBER),
        ("partialdate", ValueType.PARTIAL_DATE),
        ("money", ValueType.MONEY),
        ("choice", ValueType.TEXT),
        ("location", None),
        ("multichoice", None),
    ],
)
def test_a_field_kind_gives_its_type_or_none(
    kind: str, expected: ValueType | None
) -> None:
    """A field kind gives its type, or none if expressions cannot use it."""
    assert field_value_type(kind) is expected


def test_the_fields_an_expression_reads_are_listed_once() -> None:
    """Every field in any part of the tree, each key once."""
    expression = parse_expression(
        _wrap(_call("plus", _call("age", _field("born")), _call("age", _field("born"))))
    )

    assert field_keys(expression) == {"born"}
    assert field_keys(parse_expression(_wrap(_literal("number", 1)))) == frozenset()


@pytest.mark.parametrize(
    ("reads", "loop"),
    [
        ({}, None),
        ({"a": frozenset({"x"})}, None),
        ({"a": frozenset({"b"}), "b": frozenset({"x"})}, None),
        ({"a": frozenset({"a"})}, ["a", "a"]),
        ({"a": frozenset({"b"}), "b": frozenset({"a"})}, ["a", "b", "a"]),
        (
            {"a": frozenset({"b"}), "b": frozenset({"c"}), "c": frozenset({"b"})},
            ["b", "c", "b"],
        ),
        (
            {"a": frozenset({"c"}), "b": frozenset({"c"}), "c": frozenset()},
            None,
        ),
    ],
)
def test_a_loop_among_computed_fields_is_found(
    reads: dict[str, frozenset[str]], loop: list[str] | None
) -> None:
    """A field that reads itself, directly or through others, is a loop."""
    assert find_cycle(reads) == loop


_SIGNED = {
    "op": "related",
    "fn": "count",
    "relationship": "signed",
    "direction": "in",
}


def test_a_related_step_round_trips_and_gives_a_number() -> None:
    """A count of connected items is a number, whatever it sits inside."""
    raw = {
        "v": 1,
        "expr": {
            "op": "call",
            "fn": "plus",
            "args": [_SIGNED, {"op": "literal", "type": "number", "value": 1}],
        },
    }

    expression = parse_expression(raw)

    assert to_json(expression) == raw
    found = check_types(expression, fields=FIELDS, functions=FUNCTIONS)
    assert found is ValueType.NUMBER
    assert related_steps(expression) == {
        Related(function="count", relationship="signed", direction="in")
    }
    assert field_keys(expression) == frozenset()


@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"fn": "median"}, "expr"),
        ({"relationship": ""}, "expr"),
        ({"relationship": 3}, "expr"),
        ({"direction": "sideways"}, "expr"),
        ({"extra": 1}, "expr"),
    ],
)
def test_a_malformed_related_step_is_refused(
    change: dict[str, object], path: str
) -> None:
    """Each part is checked, and the path says where."""
    with pytest.raises(InvalidExpressionError) as refused:
        parse_expression({"v": 1, "expr": {**_SIGNED, **change}})

    assert refused.value.path == path


_WHERE = {
    "op": "and",
    "children": [
        {
            "kind": "field",
            "field_kind": "choice",
            "key": "status",
            "op": "!=",
            "value": "Wanted",
        }
    ],
}


def test_a_related_step_with_a_filter_round_trips_and_is_equal_by_content() -> None:
    """The filter is kept as written; its keys in another order are the same step."""
    raw = {"v": 1, "expr": {**_SIGNED, "where": _WHERE}}
    backwards = dict(reversed(_WHERE.items()))
    shuffled = {"v": 1, "expr": {**_SIGNED, "where": backwards}}

    expression = parse_expression(raw)

    assert to_json(expression) == raw
    assert related_steps(expression) == related_steps(parse_expression(shuffled))
    assert related_steps(expression) != {
        Related(function="count", relationship="signed", direction="in")
    }


def test_a_filter_may_narrow_a_sum_of_the_items() -> None:
    """A step that reads a field of the items takes a filter too."""
    raw = {"v": 1, "expr": {**_RATED, "on": "item", "where": _WHERE}}

    assert to_json(parse_expression(raw)) == raw


@pytest.mark.parametrize(
    "change",
    [
        {"where": "everything"},
        {"where": ["a"]},
        {"where": {"op": "and", "children": [{"x": 1}] * 600}},
        {"where": {"op": "and", "children": [object()]}},
        {"where": {1: 2}},
    ],
)
def test_a_malformed_filter_is_refused(change: dict[str, object]) -> None:
    """A filter is an object, and not a very long one."""
    with pytest.raises(InvalidExpressionError) as refused:
        parse_expression({"v": 1, "expr": {**_SIGNED, **change}})

    assert refused.value.path == "expr"


def test_a_filter_on_the_connections_is_refused() -> None:
    """A filter is about the items, so it cannot go with `on` connections."""
    with pytest.raises(InvalidExpressionError, match="items"):
        parse_expression({"v": 1, "expr": {**_RATED, "where": _WHERE}})


_RATED = {
    "op": "related",
    "fn": "avg",
    "relationship": "signed",
    "direction": "any",
    "on": "connection",
    "key": "rating",
    "result": "number",
}


def test_a_step_that_reads_a_field_gives_the_type_it_reads() -> None:
    """An average is a number; the highest of a date is a date."""
    average = parse_expression({"v": 1, "expr": _RATED})
    latest = parse_expression(
        {"v": 1, "expr": {**_RATED, "fn": "max", "key": "when", "result": "date"}}
    )

    assert to_json(average) == {"v": 1, "expr": _RATED}
    assert check_types(average, fields=FIELDS, functions=FUNCTIONS) is ValueType.NUMBER
    assert check_types(latest, fields=FIELDS, functions=FUNCTIONS) is ValueType.DATE
    on_items = parse_expression({"v": 1, "expr": {**_RATED, "on": "item"}})
    assert isinstance(on_items.root, Related)
    assert on_items.root.on == "item"


@pytest.mark.parametrize(
    "change",
    [
        {"key": ""},
        {"key": 4},
        {"on": "somewhere"},
        {"result": "text"},
        {"result": "nonsense"},
        {"fn": "sum", "result": "date"},
        {"fn": "count"},
    ],
)
def test_a_malformed_reading_step_is_refused(change: dict[str, object]) -> None:
    """A step reads a key as a type its function can use, and a count reads none."""
    with pytest.raises(InvalidExpressionError):
        parse_expression({"v": 1, "expr": {**_RATED, **change}})
