import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.modules.examples.domain.pack import ExamplePack, PackLink, PackSource
from app.modules.transfer.domain.bundle import (
    BundleCollection,
    BundleConnection,
    BundleCover,
    BundleItem,
    BundleItemType,
    BundlePreset,
    BundleRelationshipType,
    BundleView,
    parse_summary,
    unportable_condition,
)
from app.modules.transfer.domain.errors import InvalidBundleError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

INDEX_FORMAT = "menagerist-examples-index"
PACK_FORMAT = "menagerist-example-pack"
FORMAT_VERSION = 1
# v2 adds the optional `collections` section; v3 adds an item type's `cover`;
# v4 adds `requires` and `pack:ref` references; v5 adds top-level `links`;
# v6 lets a collection carry a `definition` instead of `items`; v7 lets an item
# type carry an `icon` and a `colour`; v8 lets an item type name a `parent`, the ref
# of another item type in the pack; v9 lets a relationship type name a `parent` too.
# v10 adds top-level `sources`; v11 lets a collection carry a `summary`, its totals.
# v12 adds top-level `views`, saved views of Explore.
PACK_VERSIONS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)

# Same rule as the domain's pack id; ids become file names, so keep it strict.
PACK_ID = re.compile(r"^[a-z0-9][a-z0-9-]*\Z")

_INDEX = "the examples index"
_PACK = "the pack"
_SECTIONS = {"presets", "relationship_types", "item_types", "items", "connections"}
_V2_SECTIONS = {"collections"}
_V4_KEYS = {"requires"}
_V5_KEYS = {"links"}
_V10_KEYS = {"sources"}
_V12_KEYS = {"views"}
# The views module's kinds; a pack names one, and the install checks the rest.
_VIEW_KINDS = frozenset({"map", "connections", "timeline"})


@dataclass(kw_only=True, frozen=True)
class IndexEntry:
    """One line of the catalogue index."""

    id: str
    name: str
    description: str


def _object(value: object, where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise InvalidBundleError(f"{where} must be an object")
    return value


def _array(value: object, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise InvalidBundleError(f"{where} must be an array")
    return value


def _check_keys(
    data: Mapping[str, Any],
    *,
    required: set[str],
    optional: set[str],
    where: str,
) -> None:
    missing = required - set(data)
    if missing:
        raise InvalidBundleError(f"{where} is missing {sorted(missing)[0]!r}")
    unknown = set(data) - required - optional
    if unknown:
        raise InvalidBundleError(f"{where} has unknown key {sorted(unknown)[0]!r}")


def _str(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise InvalidBundleError(f"{where} must be a string")
    return value


def _opt_str(value: object, where: str) -> str | None:
    return None if value is None else _str(value, where)


def _str_list(value: object, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    return tuple(_str(v, where) for v in _array(value, where))


def _bool(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidBundleError(f"{where} must be a boolean")
    return value


def _dict(value: object, where: str) -> dict[str, Any]:
    return dict(_object(value, where))


def _opt_object(value: object, where: str) -> dict[str, Any] | None:
    return None if value is None else _dict(value, where)


def _envelope(
    data: object,
    expected: str,
    where: str,
    versions: tuple[int, ...] = (FORMAT_VERSION,),
) -> Mapping[str, Any]:
    root = _object(data, where)
    if root.get("format") != expected:
        raise InvalidBundleError(f"{where} format must be '{expected}'")
    version = root.get("version")
    if type(version) is not int or version not in versions:
        raise InvalidBundleError(
            f"{where} version {root.get('version')!r} is not supported"
        )
    return root


def parse_index(data: object) -> list[IndexEntry]:
    """Parse `index.json`.

    Raises:
        InvalidBundleError: If the index is malformed.
    """
    root = _envelope(data, INDEX_FORMAT, _INDEX)
    _check_keys(
        root, required={"format", "version", "packs"}, optional=set(), where=_INDEX
    )
    entries: list[IndexEntry] = []
    seen: set[str] = set()
    for n, raw in enumerate(_array(root["packs"], "packs")):
        where = f"packs[{n}]"
        entry = _object(raw, where)
        _check_keys(
            entry,
            required={"id", "name", "description"},
            optional=set(),
            where=where,
        )
        pack_id = _str(entry["id"], "id")
        if not PACK_ID.match(pack_id):
            raise InvalidBundleError(f"{where} id is not a valid pack id")
        if pack_id in seen:
            raise InvalidBundleError(f"{where} id '{pack_id}' is listed twice")
        seen.add(pack_id)
        entries.append(
            IndexEntry(
                id=pack_id,
                name=_str(entry["name"], "name"),
                description=_str(entry["description"], "description"),
            )
        )
    return entries


def _section(root: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    raw = _array(root.get(name, []), name)
    return [_object(v, f"{name}[{n}]") for n, v in enumerate(raw)]


def _parse_preset(p: Mapping[str, Any]) -> BundlePreset:
    _check_keys(
        p,
        required={"ref", "kind", "label", "definition"},
        optional={"description"},
        where="a preset",
    )
    return BundlePreset(
        ref=_str(p["ref"], "ref"),
        kind=_str(p["kind"], "kind"),
        label=_str(p["label"], "label"),
        description=_opt_str(p.get("description"), "description"),
        definition=_dict(p["definition"], "definition"),
    )


def _parse_relationship_type(t: Mapping[str, Any]) -> BundleRelationshipType:
    _check_keys(
        t,
        required={"ref", "slug", "label"},
        optional={
            "reverse_label",
            "description",
            "directional",
            "attributes_schema",
            "holder",
            "source_types",
            "target_types",
            "parent",
        },
        where="a connection type",
    )
    return BundleRelationshipType(
        ref=_str(t["ref"], "ref"),
        slug=_str(t["slug"], "slug"),
        label=_str(t["label"], "label"),
        reverse_label=_opt_str(t.get("reverse_label"), "reverse_label"),
        description=_opt_str(t.get("description"), "description"),
        directional=_bool(t.get("directional", True), "directional"),
        attributes_schema=_opt_object(t.get("attributes_schema"), "attributes_schema"),
        holder=_opt_str(t.get("holder"), "holder") or "none",
        source_types=_str_list(t.get("source_types"), "source_types"),
        target_types=_str_list(t.get("target_types"), "target_types"),
        parent=_opt_str(t.get("parent"), "parent"),
    )


def _parse_cover(c: object) -> BundleCover:
    cover = _object(c, "cover")
    _check_keys(cover, required={"style"}, optional=set(), where="a cover")
    return BundleCover(style=_str(cover["style"], "style"))


def _parse_item_type(t: Mapping[str, Any]) -> BundleItemType:
    _check_keys(
        t,
        required={"ref", "slug", "label"},
        optional={
            "description",
            "attributes_schema",
            "cover",
            "icon",
            "colour",
            "parent",
        },
        where="an item type",
    )
    return BundleItemType(
        ref=_str(t["ref"], "ref"),
        slug=_str(t["slug"], "slug"),
        label=_str(t["label"], "label"),
        description=_opt_str(t.get("description"), "description"),
        attributes_schema=_opt_object(t.get("attributes_schema"), "attributes_schema"),
        cover=None if t.get("cover") is None else _parse_cover(t["cover"]),
        icon=_opt_str(t.get("icon"), "icon"),
        colour=_opt_str(t.get("colour"), "colour"),
        parent=_opt_str(t.get("parent"), "parent"),
    )


def _parse_item(i: Mapping[str, Any]) -> BundleItem:
    _check_keys(
        i,
        required={"ref", "type", "name"},
        optional={"description", "attributes", "tags", "extra_schema"},
        where="an item",
    )
    return BundleItem(
        ref=_str(i["ref"], "ref"),
        type_ref=_str(i["type"], "type"),
        name=_str(i["name"], "name"),
        description=_opt_str(i.get("description"), "description"),
        attributes=_dict(i.get("attributes", {}), "attributes"),
        tags=tuple(_str(t, "tag") for t in _array(i.get("tags", []), "tags")),
        extra_schema=_opt_object(i.get("extra_schema"), "extra_schema"),
    )


def _parse_connection(c: Mapping[str, Any], version: int) -> BundleConnection:
    _check_keys(
        c,
        required={"from", "to", "type"},
        optional={"attributes"} | ({"again"} if version >= 11 else set()),
        where="a connection",
    )
    again = c.get("again", False)
    if not isinstance(again, bool):
        raise InvalidBundleError("a connection's again is true or false")
    return BundleConnection(
        source_ref=_str(c["from"], "from"),
        target_ref=_str(c["to"], "to"),
        type_ref=_str(c["type"], "type"),
        attributes=_dict(c.get("attributes", {}), "attributes"),
        again=again,
    )


def _parse_link(c: Mapping[str, Any]) -> PackLink:
    _check_keys(
        c,
        required={"with", "from", "to", "type"},
        optional={"attributes"},
        where="a link",
    )
    return PackLink(
        with_pack=_str(c["with"], "with"),
        source_ref=_str(c["from"], "from"),
        target_ref=_str(c["to"], "to"),
        type_ref=_str(c["type"], "type"),
        attributes=_dict(c.get("attributes", {}), "attributes"),
    )


def _parse_definition(raw: object, ref: str) -> dict[str, Any]:
    definition = _dict(raw, "definition")
    found = unportable_condition(definition)
    if found is not None:
        path, reason = found
        raise InvalidBundleError(f"collection '{ref}' definition at '{path}': {reason}")
    return definition


def _parse_collection(c: Mapping[str, Any], version: int) -> BundleCollection:
    _check_keys(
        c,
        required={"ref", "name"},
        optional={"description", "items"}
        | ({"definition"} if version >= 6 else set())
        | ({"summary"} if version >= 11 else set()),
        where="a collection",
    )
    ref = _str(c["ref"], "ref")
    return BundleCollection(
        ref=ref,
        name=_str(c["name"], "name"),
        description=_opt_str(c.get("description"), "description"),
        item_refs=tuple(_str(r, "item") for r in _array(c.get("items", []), "items")),
        definition=(
            _parse_definition(c["definition"], ref) if "definition" in c else None
        ),
        summary=parse_summary(c, f"collection '{ref}'"),
    )


def _parse_all[T](
    root: Mapping[str, Any], name: str, parse: Callable[[Mapping[str, Any]], T]
) -> tuple[T, ...]:
    return tuple(parse(raw) for raw in _section(root, name))


def _parse_view(v: Mapping[str, Any]) -> BundleView:
    _check_keys(
        v,
        required={"ref", "name", "kind", "setup"},
        optional={"start"},
        where="a view",
    )
    ref = _str(v["ref"], "view ref")
    kind = _str(v["kind"], f"view '{ref}' kind")
    if kind not in _VIEW_KINDS:
        raise InvalidBundleError(
            f"view '{ref}' kind must be one of: " + ", ".join(sorted(_VIEW_KINDS))
        )
    setup = _dict(v["setup"], f"view '{ref}' setup")
    if "kind" in setup or "start" in setup:
        raise InvalidBundleError(
            f"view '{ref}' setup: give its kind and start beside it, not in it"
        )
    if isinstance(setup.get("filter"), dict):
        found = unportable_condition(setup["filter"])
        if found is not None:
            path, reason = found
            raise InvalidBundleError(f"view '{ref}' filter at '{path}': {reason}")
    return BundleView(
        ref=ref,
        name=_str(v["name"], f"view '{ref}' name"),
        kind=kind,
        setup=setup,
        start_ref=_opt_str(v.get("start"), f"view '{ref}' start"),
    )


def _parse_source(s: Mapping[str, Any]) -> PackSource:
    _check_keys(
        s,
        required={"type", "provider", "kind"},
        optional={"mapping"},
        where="a source",
    )
    return PackSource(
        type_ref=_str(s["type"], "type"),
        provider=_str(s["provider"], "provider"),
        kind=_str(s["kind"], "kind"),
        mapping={
            name: _str(target, "mapping entry")
            for name, target in _dict(s.get("mapping", {}), "mapping").items()
        },
    )


def parse_pack(data: object) -> ExamplePack:
    """Parse one pack file; unknown keys and wrong types are rejected.

    Raises:
        InvalidBundleError: If the file is malformed or the pack is inconsistent.
    """
    root = _envelope(data, PACK_FORMAT, _PACK, PACK_VERSIONS)
    optional = (
        _SECTIONS
        | (_V2_SECTIONS if root["version"] >= 2 else set())
        | (_V4_KEYS if root["version"] >= 4 else set())
        | (_V5_KEYS if root["version"] >= 5 else set())
        | (_V10_KEYS if root["version"] >= 10 else set())
        | (_V12_KEYS if root["version"] >= 12 else set())
    )
    _check_keys(
        root, required={"format", "version", "id"}, optional=optional, where=_PACK
    )
    return ExamplePack(
        id=_str(root["id"], "id"),
        presets=_parse_all(root, "presets", _parse_preset),
        relationship_types=_parse_all(
            root, "relationship_types", _parse_relationship_type
        ),
        item_types=_parse_all(root, "item_types", _parse_item_type),
        items=_parse_all(root, "items", _parse_item),
        connections=tuple(
            _parse_connection(raw, root["version"])
            for raw in _section(root, "connections")
        ),
        collections=tuple(
            _parse_collection(raw, root["version"])
            for raw in _section(root, "collections")
        ),
        links=_parse_all(root, "links", _parse_link),
        sources=_parse_all(root, "sources", _parse_source),
        views=_parse_all(root, "views", _parse_view),
        requires=tuple(
            _str(r, "requires entry")
            for r in _array(root.get("requires", []), "requires")
        ),
    )
