from pathlib import Path
from typing import Any

import pytest

from app.modules.graph.application.schema_meta import (
    archived_keys,
    check_meta_shape,
    check_progress_fields,
    check_schema_definition,
    highlights_computed,
    merge_attribute_schemas,
    required_keys,
    validation_schema,
)
from app.modules.graph.domain.errors import InvalidSchemaError

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["year"],
    "properties": {
        "year": {"type": "number"},
        "old": {"type": "string", "x-menagerist": {"kind": "text", "archived": True}},
        "live": {"type": "string", "x-menagerist": {"archived": False}},
    },
    "x-menagerist": {"version": 1, "required": ["year", 3]},
}


def test_required_keys_reads_the_namespace_and_ignores_non_strings() -> None:
    """Required keys come from the namespace; non-strings are ignored."""
    assert required_keys(_SCHEMA) == ["year"]


@pytest.mark.parametrize(
    "schema",
    [{}, {"x-menagerist": []}, {"x-menagerist": {"required": "year"}}],
)
def test_required_keys_is_empty_when_absent_or_malformed(
    schema: dict[str, Any],
) -> None:
    """Absent or malformed `required` yields no keys."""
    assert required_keys(schema) == []


def test_archived_keys_lists_only_archived_properties() -> None:
    """Only properties flagged archived are returned."""
    assert archived_keys(_SCHEMA) == {"old"}


def test_archived_keys_is_empty_without_properties() -> None:
    """A schema without properties has no archived keys."""
    assert archived_keys({"type": "object"}) == set()


def test_validation_schema_drops_root_required_and_archived_properties() -> None:
    """Root required and archived properties are dropped from a copy."""
    result = validation_schema(_SCHEMA)

    assert "required" not in result
    assert set(result["properties"]) == {"year", "live"}
    assert "required" in _SCHEMA
    assert "old" in _SCHEMA["properties"]


def test_validation_schema_keeps_properties_when_nothing_is_archived() -> None:
    """Nothing is dropped when no property is archived."""
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}

    assert validation_schema(schema) == schema


def test_validation_is_identical_without_the_namespace() -> None:
    """Namespace members never change the validation schema."""
    schema = {
        "type": "object",
        "properties": {"a": {"type": "number", "x-menagerist": {"kind": "number"}}},
        "x-menagerist": {"version": 1, "layout": [{"key": "a"}]},
    }

    assert validation_schema(schema) == schema


def test_check_meta_shape_accepts_valid_and_unknown_members() -> None:
    """Valid members and unknown members pass the shape check."""
    check_meta_shape(
        {
            "properties": {
                "a": {"x-menagerist": {"kind": "text", "future": {"x": 1}}},
                "g": {
                    "type": "array",
                    "items": {
                        "properties": {"s": {"x-menagerist": {"kind": "date"}}},
                    },
                },
                "plain": {"type": "string"},
            },
            "x-menagerist": {"version": 1, "layout": [], "required": ["a"], "z": 0},
        }
    )
    check_meta_shape({"properties": {"g": {"x-menagerist": {"columns": ["a", "b"]}}}})
    check_meta_shape({"properties": {"a": {"x-menagerist": {"multiline": True}}}})
    check_meta_shape(
        {
            "properties": {
                "a": {
                    "x-menagerist": {
                        "capture": True,
                        "barcode": True,
                        "identifies": True,
                        "hide_in_view": True,
                    }
                }
            }
        }
    )
    check_meta_shape(
        {"properties": {"a": {"x-menagerist": {"done": "x", "total": "y"}}}}
    )
    check_meta_shape({"type": "object"})
    check_meta_shape({"properties": {"a": {"items": {"type": "string"}}}})
    check_meta_shape({"properties": {"a": "not-a-dict"}})


@pytest.mark.parametrize(
    "schema",
    [
        {"x-menagerist": "no"},
        {"x-menagerist": {"version": "1"}},
        {"x-menagerist": {"version": True}},
        {"x-menagerist": {"layout": {}}},
        {"x-menagerist": {"required": "a"}},
        {"x-menagerist": {"required": [1]}},
        {"properties": {"a": {"x-menagerist": "no"}}},
        {"properties": {"a": {"x-menagerist": {"kind": 1}}}},
        {"properties": {"a": {"x-menagerist": {"archived": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"multiline": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"capture": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"barcode": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"identifies": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"hide_in_view": "yes"}}}},
        {"properties": {"a": {"x-menagerist": {"done": 3}}}},
        {"properties": {"a": {"x-menagerist": {"total": 3}}}},
        {"properties": {"a": {"x-menagerist": {"config": []}}}},
        {"properties": {"a": {"x-menagerist": {"columns": "not-a-list"}}}},
        {"properties": {"a": {"x-menagerist": {"columns": [1, 2]}}}},
        {
            "properties": {
                "g": {"items": {"properties": {"s": {"x-menagerist": {"kind": 1}}}}}
            }
        },
    ],
)
def test_check_meta_shape_rejects_wrongly_typed_members(schema: dict[str, Any]) -> None:
    """Wrongly typed known members are rejected."""
    with pytest.raises(InvalidSchemaError):
        check_meta_shape(schema)


def test_archived_keys_ignores_non_object_properties() -> None:
    """A property that is not an object cannot be archived."""
    assert archived_keys({"properties": {"a": "oops"}}) == set()


def test_only_schema_meta_reads_the_namespace() -> None:
    """No other backend source file refers to the `x-menagerist` keyword."""
    src = Path(__file__).parents[5] / "src"
    offenders = [
        path.name
        for path in src.rglob("*.py")
        if path.name != "schema_meta.py" and "x-menagerist" in path.read_text()
    ]

    assert offenders == []


def _with_highlights(highlights: object) -> dict[str, Any]:
    return {
        "properties": {
            "a": {"type": "string"},
            "b": {"type": "number"},
            "c": {"type": "string"},
            "d": {"type": "string"},
            "old": {"type": "string", "x-menagerist": {"archived": True}},
        },
        "x-menagerist": {"highlights": highlights},
    }


def test_check_meta_shape_accepts_valid_highlights() -> None:
    """Up to three unique, live fields pass; other lists are left alone."""
    check_meta_shape(_with_highlights({"card": [{"key": "a"}, {"key": "b"}]}))
    check_meta_shape(_with_highlights({"card": []}))
    check_meta_shape(_with_highlights({}))
    check_meta_shape(_with_highlights({"other": "anything"}))
    check_meta_shape(
        _with_highlights({"card": [{"key": "a"}, {"key": "b"}, {"key": "c"}]})
    )


@pytest.mark.parametrize(
    "highlights",
    [
        "no",
        {"card": "a"},
        {"card": [{"key": "a"}, {"key": "b"}, {"key": "c"}, {"key": "d"}]},
        {"card": ["a"]},
        {"card": [{"key": 1}]},
        {"card": [{}]},
        {"card": [{"key": "a"}, {"key": "a"}]},
        {"card": [{"key": "missing"}]},
        {"card": [{"key": "old"}]},
    ],
)
def test_check_meta_shape_rejects_bad_highlights(highlights: object) -> None:
    """Non-lists, too many, duplicates, unknown and archived keys are rejected."""
    with pytest.raises(InvalidSchemaError):
        check_meta_shape(_with_highlights(highlights))


def test_a_subtype_may_highlight_a_field_it_inherits() -> None:
    """With the parent's fields to hand, a highlight may name one of them."""
    own = {
        "properties": {"width": {"type": "string"}},
        "x-menagerist": {"highlights": {"card": [{"key": "width"}, {"key": "cond"}]}},
    }
    inherited = {"cond": {"type": "string"}}

    check_meta_shape(own, inherited=inherited)
    with pytest.raises(InvalidSchemaError, match="unknown field 'cond'"):
        check_meta_shape(own)


def test_an_inherited_archived_field_cannot_be_highlighted() -> None:
    """The archived rule follows the field, wherever it is defined."""
    own = {
        "properties": {"width": {"type": "string"}},
        "x-menagerist": {"highlights": {"card": [{"key": "old"}]}},
    }
    inherited = {"old": {"type": "string", "x-menagerist": {"archived": True}}}

    with pytest.raises(InvalidSchemaError, match="archived field 'old'"):
        check_meta_shape(own, inherited=inherited)


def test_check_meta_shape_rejects_highlights_without_properties() -> None:
    """A highlight cannot refer to a field when the schema has no properties."""
    with pytest.raises(InvalidSchemaError):
        check_meta_shape({"x-menagerist": {"highlights": {"card": [{"key": "a"}]}}})


def test_check_meta_shape_limits_connection_highlights_to_two() -> None:
    """The connection list allows two fields and follows the same rules."""
    check_meta_shape(_with_highlights({"connection": [{"key": "a"}, {"key": "b"}]}))
    for bad in (
        {"connection": [{"key": "a"}, {"key": "b"}, {"key": "c"}]},
        {"connection": [{"key": "old"}]},
        {"connection": [{"key": "a"}, {"key": "a"}]},
        {"connection": "a"},
    ):
        with pytest.raises(InvalidSchemaError):
            check_meta_shape(_with_highlights(bad))


def _with_table(entry: object) -> dict[str, Any]:
    return {
        "properties": {
            "a": {"type": "string"},
            "buys": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"price": {"type": "number"}, "shop": {}},
                },
            },
        },
        "x-menagerist": {"highlights": {"card": [entry]}},
    }


def test_check_meta_shape_accepts_a_table_with_a_column() -> None:
    """A highlighted table names one of its columns."""
    check_meta_shape(_with_table({"key": "buys", "column": "price"}))


@pytest.mark.parametrize(
    "entry",
    [
        {"key": "buys"},
        {"key": "buys", "column": 1},
        {"key": "buys", "column": "missing"},
        {"key": "a", "column": "price"},
    ],
)
def test_check_meta_shape_rejects_bad_table_columns(entry: object) -> None:
    """A table needs a real column, and a plain field takes none."""
    with pytest.raises(InvalidSchemaError):
        check_meta_shape(_with_table(entry))


def test_check_meta_shape_leaves_a_checklist_without_a_column() -> None:
    """A checklist is an array of objects but not a table, so it takes no column."""
    schema = _with_table({"key": "steps"})
    schema["properties"]["steps"] = {
        "type": "array",
        "items": {"type": "object", "properties": {"text": {}, "done": {}}},
        "x-menagerist": {"kind": "checklist"},
    }
    check_meta_shape(schema)


def test_check_meta_shape_rejects_a_table_without_columns() -> None:
    """A table whose items have no properties has no column to name."""
    schema = _with_table({"key": "buys", "column": "price"})
    schema["properties"]["buys"]["items"] = {"type": "object"}
    with pytest.raises(InvalidSchemaError):
        check_meta_shape(schema)


def test_check_schema_definition_accepts_a_well_shaped_schema() -> None:
    """A valid JSON Schema with a valid `x-menagerist` passes both checks."""
    check_schema_definition({"type": "object", "properties": {"a": {"type": "string"}}})


def test_check_schema_definition_rejects_invalid_json_schema() -> None:
    """A schema jsonschema itself rejects raises InvalidSchemaError."""
    with pytest.raises(InvalidSchemaError):
        check_schema_definition({"type": "not-a-type"})


def test_check_schema_definition_rejects_bad_meta_shape() -> None:
    """A structurally valid schema with a malformed `x-menagerist` still fails."""
    with pytest.raises(InvalidSchemaError):
        check_schema_definition({"type": "object", "x-menagerist": "nope"})


def test_merge_attribute_schemas_returns_none_when_both_are_absent() -> None:
    """Nothing to merge yields None."""
    assert merge_attribute_schemas(None, None) is None


def test_merge_attribute_schemas_returns_the_other_when_one_is_absent() -> None:
    """A single schema passes through unchanged."""
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    assert merge_attribute_schemas(schema, None) == {
        "type": "object",
        "properties": {"a": {"type": "string"}},
    }
    assert merge_attribute_schemas(None, schema) == {
        "type": "object",
        "properties": {"a": {"type": "string"}},
    }


def test_merge_attribute_schemas_combines_properties_from_both() -> None:
    """Properties from the type and the overlay coexist in the merge."""
    type_schema = {"type": "object", "properties": {"year": {"type": "number"}}}
    extra = {"type": "object", "properties": {"signed": {"type": "boolean"}}}

    merged = merge_attribute_schemas(type_schema, extra)

    assert merged is not None
    assert set(merged["properties"]) == {"year", "signed"}


def test_merge_attribute_schemas_raises_on_a_shared_key() -> None:
    """A per-item field cannot redefine a key the item type already has."""
    type_schema = {"type": "object", "properties": {"year": {"type": "number"}}}
    extra = {"type": "object", "properties": {"year": {"type": "string"}}}

    with pytest.raises(InvalidSchemaError, match="year"):
        merge_attribute_schemas(type_schema, extra)


def test_merge_attribute_schemas_rejects_archived_key_reused_in_overlay() -> None:
    """An archived type field's key stays reserved, even for the overlay."""
    type_schema = {
        "type": "object",
        "properties": {"year": {"type": "number", "x-menagerist": {"archived": True}}},
    }
    extra = {"type": "object", "properties": {"year": {"type": "string"}}}

    with pytest.raises(InvalidSchemaError):
        merge_attribute_schemas(type_schema, extra)


def test_merge_attribute_schemas_concatenates_required_and_layout() -> None:
    """Type fields come first in required and layout, then overlay fields."""
    type_schema = {
        "type": "object",
        "properties": {"year": {"type": "number"}},
        "x-menagerist": {"required": ["year"], "layout": [{"key": "year"}]},
    }
    extra = {
        "type": "object",
        "properties": {"signed": {"type": "boolean"}},
        "x-menagerist": {"required": ["signed"], "layout": [{"key": "signed"}]},
    }

    merged = merge_attribute_schemas(type_schema, extra)

    assert merged is not None
    assert merged["x-menagerist"]["required"] == ["year", "signed"]
    assert merged["x-menagerist"]["layout"] == [{"key": "year"}, {"key": "signed"}]


def test_merge_attribute_schemas_result_validates_identically_to_hand_written() -> None:
    """The merged schema behaves like validate_attributes expects: strippable."""
    merged = merge_attribute_schemas(
        {"type": "object", "properties": {"year": {"type": "number"}}},
        {
            "type": "object",
            "properties": {
                "old": {"type": "string", "x-menagerist": {"archived": True}}
            },
        },
    )
    assert merged is not None
    assert archived_keys(merged) == {"old"}


def _with_detail_fields(chosen: object) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "a": {"type": "string"},
            "old": {"type": "string", "x-menagerist": {"archived": True}},
        },
        "x-menagerist": {"detail_fields": chosen},
    }


def test_check_meta_shape_accepts_detail_fields() -> None:
    """A source maps to a key, even of a field since gone, so a type stays saveable."""
    check_meta_shape(_with_detail_fields({"tmdb": "a"}))
    check_meta_shape(_with_detail_fields({"tmdb": "old"}))
    check_meta_shape(_with_detail_fields({"tmdb": "missing"}))
    check_meta_shape(_with_detail_fields({}))


@pytest.mark.parametrize("chosen", ["no", ["tmdb"], {"tmdb": 1}])
def test_check_meta_shape_rejects_bad_detail_fields(chosen: object) -> None:
    """Anything but an object of names to keys is rejected."""
    with pytest.raises(InvalidSchemaError):
        check_meta_shape(_with_detail_fields(chosen))


def _progress(**meta: str | int) -> dict[str, Any]:
    """A type with a progress field reading `owned` and, by `meta`, a total."""
    return {
        "type": "object",
        "properties": {
            "owned": {"type": "number"},
            "members": {"type": "number"},
            "title": {"type": "string"},
            "gain": {
                "x-menagerist": {
                    "kind": "computed",
                    "result": "number",
                    "expression": {"v": 1, "expr": {"op": "field", "key": "owned"}},
                }
            },
            "how_far": {
                "title": "How far",
                "x-menagerist": {"kind": "progress", "done": "owned", **meta},
            },
        },
    }


def test_a_progress_field_reads_two_number_fields() -> None:
    """Stored and worked-out numbers can both be read."""
    check_schema_definition(_progress(total="members"))
    # A worked-out number counts as a number.
    check_schema_definition(_progress(total="gain"))


@pytest.mark.parametrize(
    "meta",
    [
        {},
        {"total": ""},
        {"total": 4},
        {"total": "gone"},
        {"total": "how_far"},
        {"total": "title"},
        {"total": "how_far", "done": "how_far"},
    ],
)
def test_a_progress_field_must_name_two_number_fields(meta: dict[str, Any]) -> None:
    """Both halves must be there, be numbers and not be the field itself."""
    with pytest.raises(InvalidSchemaError):
        check_schema_definition(_progress(**meta))


def test_a_progress_field_may_read_a_parents_fields() -> None:
    """A subtype's progress field reads its parent's numbers."""
    parent = {"owned": {"type": "number"}, "members": {"type": "number"}}
    own = {
        "how_far": {
            "x-menagerist": {"kind": "progress", "done": "owned", "total": "members"}
        }
    }
    check_progress_fields(own, parent)
    with pytest.raises(InvalidSchemaError):
        check_progress_fields(own)


def test_a_progress_field_holds_no_value() -> None:
    """Validation refuses any value, as for a worked-out field."""
    schema = _progress(total="members")

    assert validation_schema(schema)["properties"]["how_far"] == {"not": {}}


def _card(*keys: str, **props: Any) -> dict[str, Any]:  # noqa: ANN401
    return {
        "properties": {
            "n": {"type": "number"},
            "w": {"x-menagerist": {"kind": "computed", "result": "number"}},
            "gone": {"x-menagerist": {"kind": "computed", "archived": True}},
            **props,
        },
        "x-menagerist": {"highlights": {"card": [{"key": k} for k in keys]}},
    }


def _bar(done: str, total: str) -> dict[str, Any]:
    return {"x-menagerist": {"kind": "progress", "done": done, "total": total}}


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        (_card("w"), True),
        (_card("n"), False),
        (_card("gone"), False),
        (_card("missing"), False),
        (_card("n", "w"), True),
        (_card("bar", bar=_bar("n", "w")), True),
        (_card("bar", bar=_bar("w", "n")), True),
        (_card("bar", bar=_bar("n", "n")), False),
        (_card("bar", bar=_bar("n", "gone")), False),
        ({"properties": {"w": {"x-menagerist": {"kind": "computed"}}}}, False),
        ({"x-menagerist": {"highlights": {"card": "no"}}, "properties": {}}, False),
        (
            {"x-menagerist": {"highlights": {"card": []}}, "properties": {"n": {}}},
            False,
        ),
        (
            {
                "x-menagerist": {"highlights": {"card": ["w", {"key": 1}]}},
                "properties": {"w": {}},
            },
            False,
        ),
        ({"x-menagerist": "no", "properties": {}}, False),
    ],
)
def test_a_card_shows_a_worked_out_value_when_it_highlights_one(
    schema: dict[str, Any], expected: bool
) -> None:
    """A computed field, or a progress field that reads one, among the card's."""
    assert highlights_computed(schema) is expected


def _quantity(
    units: object, kind: str = "quantity", enum: object = "keys"
) -> dict[str, Any]:
    keys = (
        [u["key"] for u in units if isinstance(u, dict) and "key" in u]
        if isinstance(units, list)
        else []
    )
    prop: dict[str, Any] = {"x-menagerist": {"kind": kind, "unitList": units}}
    chosen = keys if enum == "keys" else enum
    if chosen is not None:
        prop["properties"] = {"unit": {"type": "string", "enum": chosen}}
    return {"properties": {"q": prop}}


def test_a_quantity_may_list_its_own_units() -> None:
    """Units are keys with an optional factor, and a factor is a number above 0."""
    check_meta_shape(_quantity([{"key": "g"}, {"key": "kg", "factor": 1000}]))


@pytest.mark.parametrize(
    "schema",
    [
        _quantity([{"key": "g"}], kind="text"),
        _quantity("g"),
        _quantity([]),
        _quantity([{"key": f"u{i}"} for i in range(60)]),
        _quantity(["g"]),
        _quantity([{"key": "g", "label": "Grams"}]),
        _quantity([{"key": ""}]),
        _quantity([{"key": " g"}]),
        _quantity([{"key": "x" * 41}]),
        _quantity([{"key": "g"}, {"key": "G"}]),
        _quantity([{"key": "g", "factor": 0}]),
        _quantity([{"key": "g", "factor": "2"}]),
        _quantity([{"key": "g", "factor": True}]),
        _quantity([{"key": "g"}], enum=None),
        _quantity([{"key": "g"}], enum=["g", "kg"]),
    ],
)
def test_a_quantity_refuses_a_malformed_unit_list(schema: dict[str, Any]) -> None:
    """Only a quantity has units, 1 to 50 well formed, matching the unit's enum."""
    with pytest.raises(InvalidSchemaError, match="unitList"):
        check_meta_shape(schema)
