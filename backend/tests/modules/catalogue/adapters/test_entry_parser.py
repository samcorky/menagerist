import json
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from app.modules.catalogue.adapters.platform.entry_parser import parse_entry
from app.modules.catalogue.domain.entry import EntrySection
from app.modules.catalogue.domain.errors import InvalidEntryError
from app.platform.shared_data import shared_data_path


def _preset_entry() -> dict[str, Any]:
    return {
        "id": "grades",
        "title": "Grades",
        "description": "d",
        "section": "choice_list",
        "presets": [
            {
                "kind": "choice_list",
                "label": "Grades",
                "description": None,
                "definition": {"options": ["A"]},
            }
        ],
    }


def _types_entry() -> dict[str, Any]:
    return {
        "id": "starter",
        "title": "Starter",
        "description": "d",
        "section": "starter_types",
        "itemTypes": [{"slug": "person", "label": "Person", "description": None}],
        "relationshipTypes": [
            {
                "slug": "part-of",
                "label": "Part of",
                "reverseLabel": "Has part",
                "description": None,
                "directional": True,
                "holder": "target",
            }
        ],
    }


def test_a_preset_entry_is_parsed_with_numbered_refs() -> None:
    """A preset entry is parsed with numbered refs."""
    entry = parse_entry(_preset_entry())
    assert entry.section is EntrySection.CHOICE_LIST
    assert [p.ref for p in entry.presets] == ["preset-1"]
    assert entry.presets[0].definition == {"options": ["A"]}


def test_a_starter_types_entry_is_parsed() -> None:
    """A starter types entry is parsed."""
    entry = parse_entry(_types_entry())
    assert entry.item_types[0].slug == "person"
    rel = entry.relationship_types[0]
    assert (rel.ref, rel.reverse_label, rel.directional, rel.holder) == (
        "part-of",
        "Has part",
        True,
        "target",
    )


def test_an_item_type_may_carry_fields_an_icon_and_a_colour() -> None:
    """Left out, they stay unset; given, they reach the bundle item type."""
    data = _types_entry()
    schema = {"type": "object", "properties": {"kind": {"type": "string"}}}
    data["itemTypes"].append(
        {
            "slug": "location",
            "label": "Location",
            "attributesSchema": schema,
            "icon": "archive",
            "colour": "amber",
        }
    )
    bare, full = parse_entry(data).item_types
    assert (bare.attributes_schema, bare.icon, bare.colour) == (None, None, None)
    assert (full.attributes_schema, full.icon, full.colour) == (
        schema,
        "archive",
        "amber",
    )


def test_an_item_type_may_name_a_parent_by_slug() -> None:
    """The parent is another type in the entry; left out, there is none."""
    data = _types_entry()
    data["itemTypes"].append(
        {"slug": "student", "label": "Student", "parent": "person"}
    )

    person, student = parse_entry(data).item_types

    assert (person.parent, student.parent) == (None, "person")


@pytest.mark.parametrize(
    "change",
    [{"parent": 3}, {"parent": ""}, {"parent": "nobody"}, {"parent": "student"}],
)
def test_a_parent_that_cannot_be_used_is_rejected(change: dict[str, Any]) -> None:
    """A parent is non-blank text naming a different type in the same entry."""
    data = _types_entry()
    data["itemTypes"].append({"slug": "student", "label": "Student", **change})
    with pytest.raises(InvalidEntryError):
        parse_entry(data)


@pytest.mark.parametrize(
    "change", [{"attributesSchema": []}, {"icon": ""}, {"colour": 3}]
)
def test_a_malformed_item_type_extra_is_rejected(change: dict[str, Any]) -> None:
    """Fields must be an object; an icon or colour non-blank text."""
    data = _types_entry()
    data["itemTypes"][0].update(change)
    with pytest.raises(InvalidEntryError):
        parse_entry(data)


def test_countries_are_generated_from_the_iso_data() -> None:
    """Countries are generated from the iso data."""
    data = _preset_entry()
    data["presets"] = {"generated": "iso-countries"}
    entry = parse_entry(data)
    with shared_data_path("data/iso-data.json").open(encoding="utf-8") as f:
        names = [c["name"] for c in json.load(f)["countries"]]
    assert entry.presets[0].label == "Countries"
    assert entry.presets[0].definition == {"options": names}


def test_a_unit_list_is_generated_from_the_shipped_units() -> None:
    """A unit list entry holds the shipped list's keys and factors, and no labels."""
    data = {**_preset_entry(), "presets": {"generated": "units", "list": "mass"}}
    entry = parse_entry(data)
    with shared_data_path("data/units.json").open(encoding="utf-8") as f:
        mass = json.load(f)["lists"]["mass"]
    preset = entry.presets[0]
    assert (preset.kind, preset.label) == ("unit_list", "Mass")
    assert preset.definition["units"][0] == {"key": "g", "factor": 1}
    assert [u["key"] for u in preset.definition["units"]] == [
        u["key"] for u in mass["units"]
    ]


def test_every_shipped_unit_list_has_a_catalogue_entry() -> None:
    """A list added to units.json also ships as an entry, so the two cannot drift."""
    with shared_data_path("data/units.json").open(encoding="utf-8") as f:
        names = set(json.load(f)["lists"])
    root = Path(str(files("app.modules.catalogue") / "entries"))
    shipped = {
        json.loads(path.read_text(encoding="utf-8"))["presets"]["list"]
        for path in root.glob("units-*.json")
    }
    assert shipped == names


@pytest.mark.parametrize(
    "change",
    [
        {"section": "nope"},
        {"id": None},
        {"id": "Bad Id"},
        {"title": ""},
        {"presets": {"generated": "unknown"}},
        {"presets": {"generated": "units", "list": "nope"}},
        {"presets": {"generated": "units"}},
        {"presets": "text"},
    ],
)
def test_a_malformed_entry_is_rejected(change: dict[str, Any]) -> None:
    """A malformed entry is rejected."""
    data = {**_preset_entry(), **change}
    if data["id"] is None:
        del data["id"]
    with pytest.raises(InvalidEntryError):
        parse_entry(data)


def test_an_entry_that_is_not_an_object_is_rejected() -> None:
    """An entry that is not an object is rejected."""
    with pytest.raises(InvalidEntryError):
        parse_entry([])


_RULE: dict[str, Any] = {
    "v": 1,
    "where": {
        "op": "and",
        "children": [{"kind": "type", "mode": "in", "in": ["person"]}],
    },
}


def test_an_entry_with_types_may_ship_smart_collections() -> None:
    """Each collection keeps its name, description and rule, with a numbered ref."""
    data = {
        **_types_entry(),
        "collections": [
            {"name": "People", "description": "Everyone.", "definition": _RULE},
            {"name": "Others", "definition": _RULE},
        ],
    }

    entry = parse_entry(data)

    assert [(c.ref, c.name, c.description) for c in entry.collections] == [
        ("collection-1", "People", "Everyone."),
        ("collection-2", "Others", None),
    ]
    assert entry.collections[0].definition == _RULE
    assert entry.bundle().collections == entry.collections


def test_a_connection_type_may_carry_fields() -> None:
    """A connection type's `attributesSchema` becomes its fields."""
    data = _types_entry()
    schema = {"type": "object", "properties": {"note": {"type": "string"}}}
    data["relationshipTypes"][0]["attributesSchema"] = schema

    entry = parse_entry(data)

    assert entry.relationship_types[0].attributes_schema == schema


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"collections": "text"}, "collections must be an array"),
        ({"collections": [{"definition": _RULE}]}, "non-blank 'name'"),
        ({"collections": [{"name": "X"}]}, "definition must be an object"),
        (
            {
                "collections": [
                    {
                        "name": "X",
                        "definition": {
                            "v": 1,
                            "where": {
                                "op": "and",
                                "children": [
                                    {"kind": "collection", "mode": "in", "in": ["a"]}
                                ],
                            },
                        },
                    }
                ]
            },
            "a collection condition cannot be in a bundle",
        ),
    ],
)
def test_a_malformed_collection_is_rejected(
    change: dict[str, Any], message: str
) -> None:
    """A collection needs a name and a rule a bundle can carry."""
    with pytest.raises(InvalidEntryError, match=message):
        parse_entry({**_types_entry(), **change})


def test_collections_need_types_alongside() -> None:
    """A preset entry cannot ship a collection: its rule would name no types."""
    data = {**_preset_entry(), "collections": [{"name": "X", "definition": _RULE}]}

    with pytest.raises(InvalidEntryError, match="collections but no types"):
        parse_entry(data)
