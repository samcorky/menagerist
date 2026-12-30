import json
import re
from typing import Any

from app.modules.catalogue.domain.entry import CatalogueEntry, EntrySection
from app.modules.catalogue.domain.errors import InvalidEntryError
from app.modules.transfer.domain.bundle import (
    BundleCollection,
    BundleItemType,
    BundlePreset,
    BundleRelationshipType,
)
from app.platform.shared_data import shared_data_path

ENTRY_ID = re.compile(r"^[a-z0-9][a-z0-9-]*\Z")
_ISO_DATA = "data/iso-data.json"
_UNITS_DATA = "data/units.json"


def _object(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InvalidEntryError(f"{where} must be an object")
    return value


def _text(data: dict[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InvalidEntryError(f"{where} needs a non-blank '{key}'")
    return value


def _countries() -> list[BundlePreset]:
    with shared_data_path(_ISO_DATA).open(encoding="utf-8") as f:
        names = [c["name"] for c in json.load(f)["countries"]]
    return [
        BundlePreset(
            ref="preset-1",
            kind="choice_list",
            label="Countries",
            definition={"options": names},
        )
    ]


def _unit_list(name: object, where: str) -> list[BundlePreset]:
    """One of the shipped unit lists, as a saved list a quantity field can use."""
    with shared_data_path(_UNITS_DATA).open(encoding="utf-8") as f:
        lists = json.load(f)["lists"]
    if not isinstance(name, str) or name not in lists:
        raise InvalidEntryError(f"{where} names a unit list that is not shipped")
    units = [
        {k: unit[k] for k in ("key", "factor") if k in unit}
        for unit in lists[name]["units"]
    ]
    return [
        BundlePreset(
            ref="preset-1",
            kind="unit_list",
            label=lists[name]["label"],
            definition={"units": units},
        )
    ]


def _presets(value: object, where: str) -> tuple[BundlePreset, ...]:
    """Read an entry's presets: a list of them, or a generated list by name."""
    if isinstance(value, list):
        items = value
    else:
        block = _object(value, f"{where} presets")
        if block.get("generated") == "iso-countries":
            return tuple(_countries())
        if block.get("generated") == "units":
            return tuple(_unit_list(block.get("list"), where))
        raise InvalidEntryError(f"{where} presets must be a list or a generated list")
    return tuple(
        BundlePreset(
            ref=f"preset-{n}",
            kind=_text(item := _object(raw, where), "kind", where),
            label=_text(item, "label", where),
            description=item.get("description"),
            definition=_object(item.get("definition"), f"{where} definition"),
        )
        for n, raw in enumerate(items, start=1)
    )


def _item_types(value: object, where: str) -> tuple[BundleItemType, ...]:
    if not isinstance(value, list):
        raise InvalidEntryError(f"{where} itemTypes must be an array")
    result = []
    for raw in value:
        item = _object(raw, where)
        slug = _text(item, "slug", where)
        schema = item.get("attributesSchema")
        result.append(
            BundleItemType(
                ref=slug,
                slug=slug,
                label=_text(item, "label", where),
                description=item.get("description"),
                attributes_schema=(
                    None
                    if schema is None
                    else _object(schema, f"{where} attributesSchema")
                ),
                icon=_optional_text(item, "icon", where),
                colour=_optional_text(item, "colour", where),
                # A catalogue type's ref is its slug, so the parent is named by slug.
                parent=_optional_text(item, "parent", where),
            )
        )
    return tuple(result)


def _slugs(data: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InvalidEntryError(f"{where} {key} must be an array of text")
    return tuple(value)


def _optional_text(data: dict[str, Any], key: str, where: str) -> str | None:
    """A key that may be left out, but is non-blank text when given."""
    return None if data.get(key) is None else _text(data, key, where)


def _relationship_types(
    value: object, where: str
) -> tuple[BundleRelationshipType, ...]:
    if not isinstance(value, list):
        raise InvalidEntryError(f"{where} relationshipTypes must be an array")
    result = []
    for raw in value:
        item = _object(raw, where)
        slug = _text(item, "slug", where)
        schema = item.get("attributesSchema")
        result.append(
            BundleRelationshipType(
                ref=slug,
                slug=slug,
                label=_text(item, "label", where),
                reverse_label=item.get("reverseLabel"),
                description=item.get("description"),
                directional=bool(item.get("directional", True)),
                attributes_schema=(
                    None
                    if schema is None
                    else _object(schema, f"{where} attributesSchema")
                ),
                holder=str(item.get("holder") or "none"),
                source_types=_slugs(item, "sourceTypes", where),
                target_types=_slugs(item, "targetTypes", where),
                parent=item.get("parent"),
            )
        )
    return tuple(result)


def _collections(value: object, where: str) -> tuple[BundleCollection, ...]:
    """Read an entry's smart collections: a name, a description and a rule each."""
    if not isinstance(value, list):
        raise InvalidEntryError(f"{where} collections must be an array")
    return tuple(
        BundleCollection(
            ref=f"collection-{n}",
            name=_text(item := _object(raw, where), "name", where),
            description=_optional_text(item, "description", where),
            definition=_object(item.get("definition"), f"{where} definition"),
        )
        for n, raw in enumerate(value, start=1)
    )


def parse_entry(data: object) -> CatalogueEntry:
    """Build an entry from its JSON, or raise `InvalidEntryError`."""
    entry = _object(data, "an entry")
    entry_id = _text(entry, "id", "an entry")
    if not ENTRY_ID.match(entry_id):
        raise InvalidEntryError(f"entry id '{entry_id}' must be lowercase and hyphens")
    where = f"entry '{entry_id}'"
    try:
        section = EntrySection(str(entry.get("section")))
    except ValueError:
        raise InvalidEntryError(f"{where} has an unknown section") from None
    return CatalogueEntry(
        id=entry_id,
        title=_text(entry, "title", where),
        description=_text(entry, "description", where),
        section=section,
        presets=_presets(entry["presets"], where) if "presets" in entry else (),
        item_types=_item_types(entry.get("itemTypes", []), where),
        relationship_types=_relationship_types(
            entry.get("relationshipTypes", []), where
        ),
        collections=_collections(entry.get("collections", []), where),
    )
