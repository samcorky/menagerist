import pytest

from app.shared_kernel.measure_shape import (
    duplicate_measure_problem,
    field_problem,
    measure_shape_problem,
)


@pytest.mark.parametrize(
    "raw",
    [
        {"fn": "count"},
        {"fn": "sum", "type": "film", "key": "price"},
        {"fn": "avg", "origin": "p1"},
        {"fn": "distinct", "type": "film", "key": "format", "origin": None},
        {"fn": "count", "type": None, "key": None, "origin": None},
        {"fn": "count", "on": "connections"},
        {"fn": "sum", "type": "bought-from", "key": "paid", "on": "connections"},
    ],
)
def test_a_well_formed_measure_has_no_problem(raw: dict[str, object]) -> None:
    """Counts need no field; other functions name a type's field or a saved one."""
    assert measure_shape_problem(raw) is None


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("sum", "is an object"),
        ({"fn": "sum", "colour": "red"}, "Unknown measure property: colour"),
        ({}, "`fn` is one of"),
        ({"fn": []}, "`fn` is one of"),
        ({"fn": {}}, "`fn` is one of"),
        ({"fn": "total"}, "`fn` is one of"),
        ({"fn": "sum"}, "`sum` needs a field"),
        ({"fn": "sum", "type": "film"}, "needs both `type` and `key`"),
        ({"fn": "sum", "key": "price"}, "needs both `type` and `key`"),
        ({"fn": "sum", "origin": "p1", "key": "k", "type": "t"}, "not both"),
        ({"fn": "sum", "origin": "p1", "key": "k"}, "not both"),
        ({"fn": "sum", "type": "film", "key": ""}, "`key` must be a non-empty"),
        ({"fn": "sum", "type": 3, "key": "k"}, "`type` must be a non-empty"),
        ({"fn": "sum", "origin": "x" * 201}, "`origin` must be a non-empty"),
        ({"fn": "sum", "type": "t", "key": "a\x00"}, "`key` must be a non-empty"),
        ({"fn": "count", "on": "items"}, "`on` is connections"),
        ({"fn": "count", "on": 3}, "`on` is connections"),
    ],
)
def test_a_malformed_measure_says_what_is_wrong(raw: object, problem: str) -> None:
    """Each rule gives its own message."""
    assert problem in (measure_shape_problem(raw) or "")


def test_a_field_with_nothing_named_is_fine_on_its_own() -> None:
    """A count names none, so the field rules alone have nothing to object to."""
    assert field_problem({}) is None


def test_a_repeated_measure_is_found_however_it_is_written() -> None:
    """The same function and field twice is a repeat, null keys or not."""
    price = {"fn": "sum", "type": "film", "key": "price"}

    assert duplicate_measure_problem([price, {"fn": "avg", "origin": "p1"}]) is None
    assert duplicate_measure_problem([{"fn": "count"}, {"fn": "count", "type": None}])
    assert duplicate_measure_problem([price, {"key": "price", **price}])
    assert duplicate_measure_problem([price, {**price, "fn": "avg"}]) is None


def test_a_kept_total_may_be_split_but_an_aggregate_measure_may_not() -> None:
    """`by` is a choice about showing a total, so only a stored one carries it."""
    split = {"fn": "sum", "type": "film", "key": "price", "by": "tag"}

    assert measure_shape_problem(split, kept=True) is None
    assert "Unknown measure property: by" in (measure_shape_problem(split) or "")


@pytest.mark.parametrize("by", ["field", "", 3, ["type"]])
def test_a_kept_total_is_split_only_these_ways(by: object) -> None:
    """The aggregate can group by more than a total is split by."""
    raw = {"fn": "count", "by": by}

    problem = measure_shape_problem(raw, kept=True) or ""

    assert "`by` is one of city, connection, country, region, tag, type" in problem


def test_the_same_total_split_two_ways_is_not_a_repeat() -> None:
    """A figure split by type and by tag is two totals; the same split twice is one."""
    price = {"fn": "sum", "type": "film", "key": "price"}

    assert duplicate_measure_problem([price, {**price, "by": "type"}]) is None
    assert (
        duplicate_measure_problem([{**price, "by": "tag"}, {**price, "by": "type"}])
        is None
    )
    assert duplicate_measure_problem([{**price, "by": "tag"}, {**price, "by": "tag"}])


@pytest.mark.parametrize(
    ("measure", "good"),
    [
        ({"fn": "count", "type": "p", "key": "born", "by": "country"}, True),
        ({"fn": "count", "by": "country", "of": {"origin": "born"}}, True),
        ({"fn": "count", "by": "country"}, False),
        ({"fn": "count", "by": "tag", "of": {"origin": "born"}}, False),
        ({"fn": "count", "by": "city", "of": "born"}, False),
        ({"fn": "count", "by": "city", "of": {"name": "born"}}, False),
        ({"fn": "count", "by": "city", "of": {}}, False),
        ({"fn": "count", "by": "city", "of": {"type": "p"}}, False),
    ],
)
def test_a_split_by_part_of_a_place_names_its_field(
    measure: dict[str, object], good: bool
) -> None:
    """The measured field, or the one `of` names, says where the parts come from."""
    assert (measure_shape_problem(measure, kept=True) is None) is good


def test_a_total_of_connections_can_be_split_and_is_not_a_repeat_of_items() -> None:
    """A kept total of connections takes a split, and is not a repeat of items."""
    paid = {"fn": "sum", "type": "bought-from", "key": "paid"}

    assert (
        measure_shape_problem({**paid, "on": "connections", "by": "tag"}, kept=True)
        is None
    )
    assert duplicate_measure_problem([paid, {**paid, "on": "connections"}]) is None


def test_only_a_total_of_connections_can_be_split_by_connection_type() -> None:
    """Items have no connection type to split by."""
    count = {"fn": "count", "by": "connection"}

    assert measure_shape_problem({**count, "on": "connections"}, kept=True) is None
    assert "connections" in str(measure_shape_problem(count, kept=True))
