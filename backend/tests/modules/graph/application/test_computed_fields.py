"""A computed field in a type's schema: what is accepted and what is refused."""

from typing import Any

import pytest

from app.modules.graph.application._validate_attributes import validate_attributes
from app.modules.graph.application.schema_meta import (
    check_computed_fields,
    check_meta_shape,
    property_value_type,
    search_excluded_keys,
)
from app.modules.graph.domain.errors import InvalidAttributesError, InvalidSchemaError
from app.modules.graph.domain.expression import ValueType
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

pytestmark = pytest.mark.fast


def _field(key: str) -> dict[str, Any]:
    return {"op": "field", "key": key}


def _call(fn: str, *args: object) -> dict[str, Any]:
    return {"op": "call", "fn": fn, "args": list(args)}


def _computed(node: object, result: str = "number") -> dict[str, Any]:
    return {
        "x-menagerist": {
            "kind": "computed",
            "result": result,
            "expression": {"v": 1, "expr": node},
        }
    }


BORN: dict[str, Any] = {"type": "string", "pattern": PARTIAL_DATE_PATTERN}
AGE = _computed(_call("age", _field("born")))


def test_an_age_from_a_birthday_is_accepted() -> None:
    """A computed field that reads a partial date field passes."""
    check_computed_fields({"born": BORN, "age": AGE})


def test_a_computed_field_may_read_an_inherited_field() -> None:
    """A subtype's field reads its parent's."""
    check_computed_fields({"age": AGE}, {"born": BORN})


def test_a_computed_field_may_read_another() -> None:
    """One worked out from another that is worked out."""
    check_computed_fields(
        {
            "born": BORN,
            "age": AGE,
            "next": _computed(_call("add", _field("age"), _field("age"))),
        }
    )


def test_the_check_runs_with_the_schema_shape_check() -> None:
    """Saving a type's schema checks its computed fields."""
    with pytest.raises(InvalidSchemaError, match="no field `born`"):
        check_meta_shape({"type": "object", "properties": {"age": AGE}})


@pytest.mark.parametrize(
    ("properties", "message"),
    [
        (
            {"age": {"x-menagerist": {"kind": "computed", "result": "number"}}},
            "/properties/age/x-menagerist/expression: an expression is an object",
        ),
        (
            {"born": BORN, "age": _computed(_call("nope", _field("born")))},
            "no function `nope`",
        ),
        ({"age": AGE}, "no field `born`"),
        (
            {"born": BORN, "age": _computed(_call("age", _field("born")), "text")},
            "result must be 'number'",
        ),
        (
            {
                "born": BORN,
                "age": {
                    "x-menagerist": {
                        **AGE["x-menagerist"],
                        "result": "date",
                    }
                },
            },
            "result must be 'number'",
        ),
        (
            {"age": {"x-menagerist": {"kind": "computed", "expression": {}}}},
            "version 1 is the only one known",
        ),
        (
            {
                "rating": {
                    "type": "number",
                    "x-menagerist": {"kind": "rating"},
                },
                "age": _computed(_call("add", _field("rating"), _field("rating"))),
            },
            "no field `rating`",
        ),
    ],
)
def test_a_computed_field_that_does_not_fit_is_refused(
    properties: dict[str, Any], message: str
) -> None:
    """A bad expression, a missing or unusable field or a wrong result is refused."""
    with pytest.raises(InvalidSchemaError, match=message):
        check_computed_fields(properties)


def _filtered(where: dict[str, Any]) -> dict[str, Any]:
    step = {
        "op": "related",
        "fn": "count",
        "relationship": "part-of",
        "direction": "in",
    }
    return _computed({**step, "where": where})


def test_a_filter_on_a_related_step_is_accepted() -> None:
    """The filter is a group of the conditions a search takes."""
    leaf = {
        "kind": "field",
        "field_kind": "choice",
        "key": "status",
        "op": "=",
        "value": "Owned",
    }

    check_computed_fields({"owned": _filtered({"op": "and", "children": [leaf]})})


def test_a_related_step_needs_no_filter() -> None:
    """A count of every connected item has none to check."""
    step = {
        "op": "related",
        "fn": "count",
        "relationship": "part-of",
        "direction": "in",
    }

    check_computed_fields({"members": _computed(step)})


@pytest.mark.parametrize(
    "where",
    [
        {"op": "and", "children": [{"kind": "nonsense"}]},
        # Another item's connections are not the far item's own to filter on.
        {
            "op": "and",
            "children": [
                {
                    "kind": "connection",
                    "mode": "exists",
                    "relationship": "x",
                    "direction": "any",
                }
            ],
        },
    ],
)
def test_a_filter_that_is_not_a_search_is_refused(where: dict[str, Any]) -> None:
    """It is checked when the field is saved, not left to read as missing."""
    with pytest.raises(InvalidSchemaError, match="where"):
        check_computed_fields({"owned": _filtered(where)})


def test_computed_fields_that_read_each_other_are_refused() -> None:
    """A loop, however it goes round, is refused with the way round."""
    properties = {
        "a": _computed(_call("add", _field("b"), _field("b"))),
        "b": _computed(_call("add", _field("a"), _field("a"))),
    }

    with pytest.raises(InvalidSchemaError, match="a > b > a"):
        check_computed_fields(properties)


def test_a_computed_field_that_reads_itself_is_refused() -> None:
    """A field cannot be worked out from itself."""
    with pytest.raises(InvalidSchemaError, match="a > a"):
        check_computed_fields({"a": _computed(_call("add", _field("a"), _field("a")))})


def test_a_value_is_never_saved_for_a_computed_field() -> None:
    """The validation schema allows no value for it."""
    schema = {"type": "object", "properties": {"born": BORN, "age": AGE}}

    validate_attributes(schema, {"born": "1990"})
    with pytest.raises(InvalidAttributesError):
        validate_attributes(schema, {"born": "1990", "age": 36})


def test_a_computed_field_is_not_searched_as_text() -> None:
    """Attribute search skips it."""
    schema = {"type": "object", "properties": {"born": BORN, "age": AGE}}

    assert search_excluded_keys(schema) == ["age"]


@pytest.mark.parametrize(
    ("prop", "expected"),
    [
        ({"type": "number"}, ValueType.NUMBER),
        ({"type": "integer"}, ValueType.NUMBER),
        ({"type": "boolean"}, ValueType.BOOLEAN),
        ({"type": "string", "format": "date"}, ValueType.DATE),
        ({"type": "string", "pattern": PARTIAL_DATE_PATTERN}, ValueType.PARTIAL_DATE),
        ({"type": "string", "enum": ["a"]}, ValueType.TEXT),
        ({"type": "string", "x-menagerist": {"kind": "longtext"}}, ValueType.TEXT),
        ({"type": "object", "x-menagerist": {"kind": "money"}}, ValueType.MONEY),
        ({"type": "number", "x-menagerist": {"kind": "rating"}}, None),
        ({"type": "array"}, None),
        ("text", None),
        (AGE, ValueType.NUMBER),
        ({"x-menagerist": {"kind": "computed", "result": "nope"}}, None),
    ],
)
def test_a_field_gives_the_type_its_kind_or_shape_says(
    prop: object, expected: ValueType | None
) -> None:
    """A kind decides where it has one; otherwise the shape does."""
    assert property_value_type(prop) is expected
