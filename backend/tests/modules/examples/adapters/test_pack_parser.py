import copy
from dataclasses import asdict
from typing import Any

import pytest

from app.modules.examples.adapters.platform.pack_parser import parse_index, parse_pack
from app.modules.transfer.domain.bundle import BundleCover
from app.modules.transfer.domain.errors import InvalidBundleError

_INDEX: dict[str, Any] = {
    "format": "menagerist-examples-index",
    "version": 1,
    "packs": [{"id": "demo", "name": "Demo", "description": "A demo"}],
}


def test_parses_a_pack(pack_data: dict[str, Any]) -> None:
    """A valid pack parses into domain values."""
    pack = parse_pack(pack_data)

    assert pack.id == "demo"
    assert pack.counts.items == 2
    assert pack.items[0].tags == ("x",)
    assert pack.items[0].type_ref == "thing"
    assert pack.relationship_types[0].reverse_label == "Made"
    assert pack.relationship_types[0].directional is True
    assert pack.connections[0].source_ref == "a"
    assert pack.presets[0].definition == {"options": ["Mint"]}


def test_parses_optional_fields(pack_data: dict[str, Any]) -> None:
    """Optional fields are carried through when given."""
    pack_data["relationship_types"][0]["directional"] = False
    pack_data["relationship_types"][0]["holder"] = "target"
    pack_data["item_types"][0]["attributes_schema"] = {"type": "object"}
    pack_data["items"][0]["attributes"] = {"k": 1}

    pack = parse_pack(pack_data)

    assert pack.relationship_types[0].directional is False
    assert pack.relationship_types[0].holder == "target"
    assert pack.item_types[0].attributes_schema == {"type": "object"}
    assert pack.items[0].attributes == {"k": 1}


def _mutated(data: dict[str, Any], path: list[str | int], value: object) -> object:
    data = copy.deepcopy(data)
    target: Any = data
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return data


_BAD: list[tuple[list[str | int], object]] = [
    (["format"], "other"),
    (["version"], 13),
    (["surprise"], 1),
    (["items"], "nope"),
    (["items", 0], "nope"),
    (["items", 0, "colour"], "red"),
    (["items", 0, "type"], 5),
    (["items", 0, "tags"], "x"),
    (["items", 0, "tags"], [1]),
    (["items", 0, "attributes"], []),
    (["items", 0, "extra_schema"], "x"),
    (["items", 0, "description"], 3),
    (["relationship_types", 0, "directional"], "yes"),
    (["relationship_types", 0, "directional"], 1),
    (["relationship_types", 0, "attributes_schema"], []),
    (["relationship_types", 0, "holder"], 3),
    (["relationship_types", 0, "holder"], "middle"),
    (["item_types", 0, "attributes_schema"], "x"),
    (["presets", 0, "definition"], []),
    (["connections", 0, "attributes"], "x"),
    (["connections", 0, "extra"], 1),
]


@pytest.mark.parametrize(("path", "value"), _BAD)
def test_a_malformed_pack_is_an_invalid_pack_error(
    pack_data: dict[str, Any], path: list[str | int], value: object
) -> None:
    """Bad values, unknown keys and wrong types raise `InvalidBundleError`."""
    with pytest.raises(InvalidBundleError):
        parse_pack(_mutated(pack_data, path, value))


@pytest.mark.parametrize(
    ("section", "key"),
    [
        (None, "id"),
        ("items", "name"),
        ("items", "type"),
        ("connections", "type"),
        ("presets", "definition"),
        ("relationship_types", "label"),
        ("item_types", "slug"),
    ],
)
def test_a_missing_key_is_an_invalid_pack_error(
    pack_data: dict[str, Any], section: str | None, key: str
) -> None:
    """A missing required key raises `InvalidBundleError`."""
    target = pack_data if section is None else pack_data[section][0]
    del target[key]

    with pytest.raises(InvalidBundleError):
        parse_pack(pack_data)


@pytest.mark.parametrize("data", [[], "x", None, 3])
def test_a_non_object_root_is_an_invalid_pack_error(data: object) -> None:
    """A root that is not an object raises `InvalidBundleError`."""
    with pytest.raises(InvalidBundleError):
        parse_pack(data)


def test_parses_an_index() -> None:
    """A valid index parses into entries."""
    entries = parse_index(_INDEX)

    assert [(e.id, e.name, e.description) for e in entries] == [
        ("demo", "Demo", "A demo")
    ]


@pytest.mark.parametrize(
    "data",
    [
        [],
        {**_INDEX, "format": "x"},
        {**_INDEX, "version": 2},
        {**_INDEX, "packs": [{"id": "demo"}]},
        {**_INDEX, "packs": "nope"},
        {**_INDEX, "packs": [{"id": 1, "name": "n", "description": "d"}]},
        {**_INDEX, "extra": 1},
        {k: v for k, v in _INDEX.items() if k != "packs"},
    ],
)
def test_a_malformed_index_is_an_invalid_pack_error(data: object) -> None:
    """A malformed index raises `InvalidBundleError`."""
    with pytest.raises(InvalidBundleError):
        parse_index(data)


@pytest.mark.parametrize("pack_id", ["../x", "a/b", "/abs", "A_B", ""])
def test_an_index_id_that_is_not_a_valid_pack_id_is_rejected(pack_id: str) -> None:
    """Index ids become file names, so unsafe ones are rejected."""
    packs = [{"id": pack_id, "name": "n", "description": "d"}]

    with pytest.raises(InvalidBundleError):
        parse_index({**_INDEX, "packs": packs})


def test_a_duplicate_index_id_is_rejected() -> None:
    """The same id cannot be listed twice."""
    entry = {"id": "demo", "name": "n", "description": "d"}

    with pytest.raises(InvalidBundleError):
        parse_index({**_INDEX, "packs": [entry, entry]})


@pytest.mark.parametrize("version", [True, 1.0])
def test_a_version_that_is_not_the_integer_one_is_rejected(
    pack_data: dict[str, Any], version: object
) -> None:
    """`true` and `1.0` equal 1 in Python but are not the integer version."""
    with pytest.raises(InvalidBundleError):
        parse_index({**_INDEX, "version": version})
    with pytest.raises(InvalidBundleError):
        parse_pack({**pack_data, "version": version})


def _v2_with_collections(pack_data: dict[str, Any]) -> dict[str, Any]:
    return {
        **pack_data,
        "version": 2,
        "collections": [
            {
                "ref": "starters",
                "name": "Starters",
                "description": "Where to begin",
                "items": ["a", "b"],
            },
            {"ref": "just-a", "name": "Just A", "items": ["a"]},
        ],
    }


def test_parses_a_v2_pack_with_collections(pack_data: dict[str, Any]) -> None:
    """A version 2 pack carries its collections and counts them."""
    pack = parse_pack(_v2_with_collections(pack_data))

    assert pack.counts.collections == 2
    assert pack.collections[0].ref == "starters"
    assert pack.collections[0].description == "Where to begin"
    assert pack.collections[0].item_refs == ("a", "b")
    assert pack.collections[1].description is None


def test_a_v1_pack_has_no_collections(pack_data: dict[str, Any]) -> None:
    """A version 1 pack still parses, with an empty collections section."""
    pack = parse_pack(pack_data)

    assert pack.collections == ()
    assert pack.counts.collections == 0


def test_a_v2_pack_may_omit_collections(pack_data: dict[str, Any]) -> None:
    """Version 2 allows the section but does not require it."""
    pack = parse_pack({**pack_data, "version": 2})

    assert pack.collections == ()


def test_collections_on_a_v1_pack_are_rejected(pack_data: dict[str, Any]) -> None:
    """The `collections` section needs version 2."""
    data = {**_v2_with_collections(pack_data), "version": 1}

    with pytest.raises(InvalidBundleError, match="collections"):
        parse_pack(data)


_BAD_COLLECTION: list[tuple[list[str | int], object]] = [
    (["collections", 0, "colour"], "red"),
    (["collections", 0, "ref"], 5),
    (["collections", 0, "ref"], "Bad Ref"),
    (["collections", 0, "name"], 5),
    (["collections", 0, "name"], "   "),
    (["collections", 0, "description"], 3),
    (["collections", 0, "items"], "a"),
    (["collections", 0, "items"], [1]),
    (["collections", 0, "items"], []),
    (["collections", 0, "items"], ["a", "a"]),
    (["collections", 0, "items"], ["a", "zz"]),
    (["collections", 1, "ref"], "starters"),
    (["collections", 0], "nope"),
    (["collections"], "nope"),
]


@pytest.mark.parametrize(("path", "value"), _BAD_COLLECTION)
def test_a_malformed_collection_is_an_invalid_pack_error(
    pack_data: dict[str, Any], path: list[str | int], value: object
) -> None:
    """Bad collection keys, types, names, members and refs are rejected."""
    with pytest.raises(InvalidBundleError):
        parse_pack(_mutated(_v2_with_collections(pack_data), path, value))


@pytest.mark.parametrize("key", ["ref", "name", "items"])
def test_a_collection_missing_a_key_is_an_invalid_pack_error(
    pack_data: dict[str, Any], key: str
) -> None:
    """`ref`, `name` and `items` are required on a collection."""
    data = _v2_with_collections(pack_data)
    del data["collections"][0][key]

    with pytest.raises(InvalidBundleError):
        parse_pack(data)


def test_a_v3_pack_parses_item_type_covers(pack_data: dict[str, Any]) -> None:
    """A version 3 item type may carry a cover style."""
    pack_data["version"] = 3
    pack_data["item_types"][0]["cover"] = {"style": "poster"}

    pack = parse_pack(pack_data)

    assert isinstance(pack.item_types[0].cover, BundleCover)
    assert pack.item_types[0].cover.style == "poster"
    assert asdict(pack.counts) == {
        "presets": 1,
        "relationship_types": 1,
        "item_types": 1,
        "items": 2,
        "connections": 1,
        "collections": 0,
        "views": 0,
    }


def test_a_v7_pack_parses_item_type_icons_and_colours(
    pack_data: dict[str, Any],
) -> None:
    """A version 7 item type may carry an icon and a colour."""
    pack_data["version"] = 7
    pack_data["item_types"][0]["icon"] = "camera"
    pack_data["item_types"][0]["colour"] = "pink"

    item_type = parse_pack(pack_data).item_types[0]

    assert (item_type.icon, item_type.colour) == ("camera", "pink")


def test_an_icon_and_colour_are_optional(pack_data: dict[str, Any]) -> None:
    """Item types without an icon or colour parse with both unset."""
    item_type = parse_pack(pack_data).item_types[0]

    assert (item_type.icon, item_type.colour) == (None, None)


@pytest.mark.parametrize("key", ["icon", "colour"])
def test_a_non_string_icon_or_colour_is_rejected(
    pack_data: dict[str, Any], key: str
) -> None:
    """The icon and colour must be strings."""
    pack_data["item_types"][0][key] = 5

    with pytest.raises(InvalidBundleError):
        parse_pack(pack_data)


def _with_a_subtype(pack_data: dict[str, Any], **change: object) -> dict[str, Any]:
    """The pack with a second item type, `child`, whose parent is `thing`."""
    child = {"ref": "child", "slug": "child", "label": "Child", "parent": "thing"}
    pack_data["item_types"].append({**child, **change})
    return pack_data


def test_a_v8_pack_parses_an_item_types_parent(pack_data: dict[str, Any]) -> None:
    """A version 8 item type may name the ref of its parent, in either order."""
    pack_data["version"] = 8

    pack = parse_pack(_with_a_subtype(pack_data))

    assert [t.parent for t in pack.item_types] == [None, "thing"]


def test_a_parent_is_optional(pack_data: dict[str, Any]) -> None:
    """Item types without a parent parse with it unset."""
    assert parse_pack(pack_data).item_types[0].parent is None


@pytest.mark.parametrize(
    ("parent", "message"),
    [(5, "parent"), ("gone", "not in the file"), ("child", "its own parent")],
)
def test_a_parent_that_cannot_be_used_is_rejected(
    pack_data: dict[str, Any], parent: object, message: str
) -> None:
    """The parent must be text naming another item type in the pack."""
    pack_data["version"] = 8

    with pytest.raises(InvalidBundleError, match=message):
        parse_pack(_with_a_subtype(pack_data, parent=parent))


def test_a_cover_is_optional(pack_data: dict[str, Any]) -> None:
    """Item types without a cover parse with `cover` unset, on every version."""
    for version in (1, 2, 3):
        pack = parse_pack({**pack_data, "version": version})
        assert pack.item_types[0].cover is None


@pytest.mark.parametrize("version", [1, 2])
def test_a_cover_is_accepted_on_older_versions(
    pack_data: dict[str, Any], version: int
) -> None:
    """The parser does not gate `cover` by version; it is documented as v3."""
    pack_data["version"] = version
    pack_data["item_types"][0]["cover"] = {"style": "box"}

    cover = parse_pack(pack_data).item_types[0].cover
    assert cover is not None
    assert cover.style == "box"


@pytest.mark.parametrize(
    "cover",
    [
        {"style": "hologram"},
        {"style": 3},
        {},
        {"style": "card", "colour": "red"},
        "poster",
        ["card"],
    ],
)
def test_a_malformed_cover_is_an_invalid_pack_error(
    pack_data: dict[str, Any], cover: object
) -> None:
    """Unknown styles, wrong types, missing or extra keys are rejected."""
    pack_data["version"] = 3
    pack_data["item_types"][0]["cover"] = cover

    with pytest.raises(InvalidBundleError):
        parse_pack(pack_data)


def test_a_null_cover_means_no_cover(pack_data: dict[str, Any]) -> None:
    """An explicit `cover: null` parses as no cover."""
    pack_data["item_types"][0]["cover"] = None

    assert parse_pack(pack_data).item_types[0].cover is None


def test_a_v3_pack_may_carry_collections(pack_data: dict[str, Any]) -> None:
    """Version 3 keeps the `collections` section that version 2 introduced."""
    pack = parse_pack({**_v2_with_collections(pack_data), "version": 3})

    assert pack.counts.collections == 2


def test_an_unknown_cover_style_names_its_item_type(
    pack_data: dict[str, Any],
) -> None:
    """The error says which item type has the bad style."""
    pack_data["item_types"][0]["cover"] = {"style": "hologram"}

    with pytest.raises(InvalidBundleError, match="'thing'"):
        parse_pack(pack_data)


def _v4(pack_data: dict[str, Any], **extra: object) -> dict[str, Any]:
    return {**pack_data, "version": 4, **extra}


def test_a_v4_pack_parses_requires_and_prefixed_refs(
    pack_data: dict[str, Any],
) -> None:
    """Version 4 carries `requires` and cross-pack refs."""
    data = _v4(
        pack_data,
        id="addon",
        requires=["base"],
        item_types=[],
        relationship_types=[],
        presets=[],
        items=[{"ref": "n", "type": "base:thing", "name": "N"}],
        connections=[{"from": "n", "to": "base:a", "type": "base:by"}],
        collections=[{"ref": "c", "name": "C", "items": ["n", "base:a"]}],
    )
    pack = parse_pack(data)
    assert pack.requires == ("base",)
    assert pack.items[0].type_ref == "base:thing"
    assert len(pack.external_refs()) == 3


def test_requires_may_be_empty_or_absent_on_v4(pack_data: dict[str, Any]) -> None:
    """No `requires`, or an empty one, means an ordinary pack."""
    assert parse_pack(_v4(pack_data)).requires == ()
    assert parse_pack(_v4(pack_data, requires=[])).requires == ()


@pytest.mark.parametrize("version", [1, 2, 3])
def test_requires_below_v4_is_rejected(pack_data: dict[str, Any], version: int) -> None:
    """Older versions do not know `requires`."""
    with pytest.raises(InvalidBundleError, match="requires"):
        parse_pack({**pack_data, "version": version, "requires": ["base"]})


@pytest.mark.parametrize(
    ("requires", "message"),
    [
        ("base", "requires must be an array"),
        (None, "requires must be an array"),
        ([1], "requires entry must be a string"),
        (["base", "base"], "'base' more than once"),
        (["demo"], "'demo' cannot require itself"),
        (["Bad Id"], "'Bad Id' must be"),
        (["base\n"], "must be lowercase"),
    ],
)
def test_a_malformed_requires_is_rejected(
    pack_data: dict[str, Any], requires: object, message: str
) -> None:
    """Non-list, non-string, duplicate, self and malformed ids fail."""
    with pytest.raises(InvalidBundleError, match=message):
        parse_pack(_v4(pack_data, requires=requires))


@pytest.mark.parametrize(
    ("path", "ref"),
    [
        (["connections", 0, "from"], "other:a"),
        (["connections", 0, "to"], "other:a"),
        (["connections", 0, "type"], "other:by"),
    ],
)
def test_an_unrequired_prefix_in_a_connection_is_rejected(
    pack_data: dict[str, Any], path: list[str | int], ref: str
) -> None:
    """Connection ends and type need their pack in requires."""
    with pytest.raises(InvalidBundleError, match=ref):
        parse_pack(_mutated(_v4(pack_data), path, ref))


def test_an_unrequired_prefix_in_a_collection_is_rejected(
    pack_data: dict[str, Any],
) -> None:
    """A collection item needs its pack in requires."""
    data = _v4(pack_data, collections=[{"ref": "c", "name": "C", "items": ["other:a"]}])
    with pytest.raises(InvalidBundleError, match="other:a"):
        parse_pack(data)


def test_a_trailing_newline_is_rejected_in_refs_and_pack_ids(
    pack_data: dict[str, Any],
) -> None:
    """`$` would accept a trailing newline; matching must be strict."""
    with pytest.raises(InvalidBundleError):
        parse_pack({**pack_data, "id": "demo\n"})
    pack_data["items"][0]["ref"] = "a\n"
    with pytest.raises(InvalidBundleError):
        parse_pack(pack_data)


def test_a_prefix_not_in_requires_names_the_ref(pack_data: dict[str, Any]) -> None:
    """A cross-pack ref needs its pack in `requires`."""
    pack_data["items"][0]["type"] = "base:thing"
    with pytest.raises(InvalidBundleError, match="base:thing"):
        parse_pack(_v4(pack_data))


def test_a_prefixed_own_definition_is_rejected(pack_data: dict[str, Any]) -> None:
    """A colon in a pack's own ref is a parse error."""
    pack_data["items"][0]["ref"] = "base:a"
    with pytest.raises(InvalidBundleError, match="base:a"):
        parse_pack(_v4(pack_data, requires=["base"]))


def test_a_ref_with_two_colons_is_rejected(pack_data: dict[str, Any]) -> None:
    """Exactly one colon is allowed."""
    pack_data["items"][0]["type"] = "base:x:y"
    with pytest.raises(InvalidBundleError, match="exactly one colon"):
        parse_pack(_v4(pack_data, requires=["base"]))


def test_older_packs_still_parse_unchanged(pack_data: dict[str, Any]) -> None:
    """Versions 1 to 3 have no requires."""
    for version in (1, 2, 3):
        assert parse_pack({**pack_data, "version": version}).requires == ()


_RULE = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "favourite", "value": True}]},
}


def _v6_with_definition(pack_data: dict[str, Any], **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    collection = {"ref": "smart", "name": "Smart", "definition": _RULE, **extra}
    return {**pack_data, "version": 6, "collections": [collection]}


def test_parses_a_v6_smart_collection(pack_data: dict[str, Any]) -> None:
    """A version 6 collection may carry a definition instead of items."""
    pack = parse_pack(_v6_with_definition(pack_data))

    [collection] = pack.collections
    assert collection.definition == _RULE
    assert collection.item_refs == ()
    assert pack.counts.collections == 1


def test_a_v6_pack_still_takes_manual_collections(pack_data: dict[str, Any]) -> None:
    """Items stay valid at version 6."""
    data = {
        **pack_data,
        "version": 6,
        "collections": [{"ref": "a", "name": "A", "items": ["a"]}],
    }

    assert parse_pack(data).collections[0].definition is None


def test_a_definition_before_v6_is_rejected(pack_data: dict[str, Any]) -> None:
    """`definition` needs version 6."""
    data = _v6_with_definition(pack_data)
    data["version"] = 5

    with pytest.raises(InvalidBundleError, match="definition"):
        parse_pack(data)


def test_a_collection_with_items_and_a_definition_is_rejected(
    pack_data: dict[str, Any],
) -> None:
    """One or the other, never both."""
    with pytest.raises(InvalidBundleError, match="both items and a definition"):
        parse_pack(_v6_with_definition(pack_data, items=["a"]))


def test_a_collection_with_neither_is_rejected(pack_data: dict[str, Any]) -> None:
    """A collection needs items or a definition."""
    data = _v6_with_definition(pack_data)
    del data["collections"][0]["definition"]

    with pytest.raises(InvalidBundleError, match="no items or definition"):
        parse_pack(data)


@pytest.mark.parametrize("definition", [[], "x", 3, None])
def test_a_non_object_definition_is_rejected(
    pack_data: dict[str, Any], definition: object
) -> None:
    """The definition must be an object."""
    with pytest.raises(InvalidBundleError, match="definition"):
        parse_pack(_v6_with_definition(pack_data, definition=definition))


def test_a_collection_condition_is_rejected_with_its_path(
    pack_data: dict[str, Any],
) -> None:
    """A pack cannot name another collection: it would need an id."""
    rule = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [
                {"kind": "favourite", "value": True},
                {"op": "not", "children": [{"kind": "collection", "mode": "any"}]},
            ],
        },
    }

    with pytest.raises(
        InvalidBundleError,
        match=r"'smart' definition at 'where\.children\[1\]\.children\[0\]': "
        + "a collection condition",
    ):
        parse_pack(_v6_with_definition(pack_data, definition=rule))


@pytest.mark.parametrize("mode", ["to", "exists"])
def test_a_connection_to_one_item_is_rejected_with_its_path(
    pack_data: dict[str, Any], mode: str
) -> None:
    """A connection `item` is an id, even in a far-end `where`."""
    item = {"kind": "connection", "mode": mode, "item": "0190-not-portable"}
    rule = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [
                {
                    "kind": "connection",
                    "mode": "exists",
                    "where": {"op": "and", "children": [item]},
                }
            ],
        },
    }

    with pytest.raises(
        InvalidBundleError,
        match=r"where\.children\[0\]\.where\.children\[0\].*one item",
    ):
        parse_pack(_v6_with_definition(pack_data, definition=rule))


def test_portable_connection_conditions_are_accepted(
    pack_data: dict[str, Any],
) -> None:
    """`exists` and `none` by relationship slug are allowed."""
    rule = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [
                {
                    "kind": "connection",
                    "mode": "none",
                    "relationship": "by",
                    "direction": "out",
                }
            ],
        },
    }

    assert parse_pack(_v6_with_definition(pack_data, definition=rule)).collections


_TOTALS = [{"fn": "sum", "type": "bought-from", "key": "paid", "on": "connections"}]


def test_parses_a_v11_collection_with_totals(pack_data: dict[str, Any]) -> None:
    """A version 11 collection may carry the totals it shows."""
    data = _v6_with_definition(pack_data, summary=_TOTALS)
    data["version"] = 11

    [collection] = parse_pack(data).collections

    assert collection.summary == tuple(_TOTALS)


def test_totals_before_v11_are_rejected(pack_data: dict[str, Any]) -> None:
    """`summary` needs version 11."""
    data = _v6_with_definition(pack_data, summary=_TOTALS)

    with pytest.raises(InvalidBundleError, match="summary"):
        parse_pack(data)


@pytest.mark.parametrize(
    "summary", ["sum", [{"fn": "nope"}], [*_TOTALS, *_TOTALS]], ids=str
)
def test_malformed_totals_are_rejected(
    pack_data: dict[str, Any], summary: object
) -> None:
    """Totals are a list of distinct, well-formed measures."""
    data = _v6_with_definition(pack_data, summary=summary)
    data["version"] = 11

    with pytest.raises(InvalidBundleError, match="summary"):
        parse_pack(data)


def test_a_repeated_connection_is_marked_again(pack_data: dict[str, Any]) -> None:
    """From version 11 a connection may say it is one more between the same items."""
    pack_data["version"] = 11
    pack_data["connections"][0]["again"] = True

    assert parse_pack(pack_data).connections[0].again is True


@pytest.mark.parametrize(("version", "value"), [(10, True), (11, "yes")])
def test_again_needs_version_11_and_a_yes_or_no(
    pack_data: dict[str, Any], version: int, value: object
) -> None:
    """Older packs have no `again`, and it is true or false."""
    pack_data["version"] = version
    pack_data["connections"][0]["again"] = value

    with pytest.raises(InvalidBundleError):
        parse_pack(pack_data)


def _v12_with_view(pack_data: dict[str, Any], **view: object) -> dict[str, Any]:
    data = copy.deepcopy(pack_data)
    data["version"] = 12
    data["views"] = [
        {
            "ref": "when",
            "name": "When",
            "kind": "timeline",
            "setup": {"type": "thing"},
            **view,
        }
    ]
    return data


def test_a_v12_pack_parses_its_views(pack_data: dict[str, Any]) -> None:
    """With what they show, and the item one starts from."""
    data = _v12_with_view(pack_data, kind="connections", setup={}, start="a")

    pack = parse_pack(data)

    (view,) = pack.views
    assert (view.ref, view.name, view.kind, view.start_ref) == (
        "when",
        "When",
        "connections",
        "a",
    )
    assert pack.counts.views == 1


def test_views_before_v12_are_rejected(pack_data: dict[str, Any]) -> None:
    """As any key a version does not know is."""
    data = _v12_with_view(pack_data)
    data["version"] = 11

    with pytest.raises(InvalidBundleError, match="views"):
        parse_pack(data)


@pytest.mark.parametrize(
    ("view", "message"),
    [
        ({"kind": "list"}, "kind must be one of: connections, map, timeline"),
        ({"setup": {"kind": "map"}}, "give its kind and start beside it"),
        ({"setup": {"start": "a"}}, "give its kind and start beside it"),
        ({"setup": []}, "setup"),
        ({"start": "nobody"}, "starts from 'nobody', which is not an item here"),
        ({"name": " "}, "needs a name of 1 to 120 characters"),
        ({"ref": "Bad Ref"}, "view"),
        ({"colour": "red"}, "colour"),
        (
            {
                "setup": {
                    "filter": {
                        "v": 1,
                        "where": {
                            "op": "and",
                            "children": [{"kind": "collection", "mode": "any"}],
                        },
                    }
                }
            },
            r"'when' filter at 'where\.children\[0\]': a collection condition",
        ),
    ],
)
def test_a_view_that_cannot_be_is_rejected(
    pack_data: dict[str, Any], view: dict[str, Any], message: str
) -> None:
    """Saying which and why."""
    with pytest.raises(InvalidBundleError, match=message):
        parse_pack(_v12_with_view(pack_data, **view))


def test_two_views_cannot_share_a_ref(pack_data: dict[str, Any]) -> None:
    """Refs are unique within a kind."""
    data = _v12_with_view(pack_data)
    data["views"].append(dict(data["views"][0]))

    with pytest.raises(InvalidBundleError, match="view"):
        parse_pack(data)
