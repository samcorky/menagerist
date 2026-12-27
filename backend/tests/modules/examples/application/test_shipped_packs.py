"""Contract every pack in `app/modules/examples/packs/` must meet.

Adding a pack to `index.json` adds it to these tests automatically.
"""

import json
import re
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft202012Validator

from app.modules.examples.adapters.platform.file_pack_catalogue import FilePackCatalogue
from app.modules.examples.adapters.platform.in_memory_type_source_target import (
    InMemoryTypeSourceTarget,
)
from app.modules.examples.adapters.platform.pack_parser import parse_index
from app.modules.examples.application.install_example_pack import (
    InstallExamplePack,
    InstallExamplePackCommand,
)
from app.modules.examples.application.uninstall_example_pack import (
    UninstallExamplePack,
    UninstallExamplePackCommand,
)
from app.modules.transfer.domain.bundle import BundleItemType, preset_refs
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.modules.examples.domain.pack import ExamplePack
    from tests.modules.examples.conftest import MakeWorld, World

_PACK_IDS = [
    entry.id
    for entry in parse_index(
        json.loads(
            (
                Path(str(files("app.modules.examples"))) / "packs" / "index.json"
            ).read_text(encoding="utf-8")
        )
    )
]
_LIMIT = 1000
_AMERICAN = re.compile(
    r"\b(color|favorite|organize|center|theater|gray|realize|honor)(s|d|ed|ing)?\b",
    re.IGNORECASE,
)


async def _load(pack_id: str) -> ExamplePack:
    pack = await FilePackCatalogue().get(pack_id)
    assert pack is not None, f"{pack_id}: the index lists it but it did not load"
    return pack


async def _required(pack: ExamplePack) -> dict[str, ExamplePack]:
    """Every pack `pack` requires, by id (add-ons of add-ons included)."""
    found: dict[str, ExamplePack] = {}
    for pack_id in pack.requires:
        if pack_id not in found:
            base = await _load(pack_id)
            found[pack_id] = base
            found |= await _required(base)
    return found


async def _linked(pack: ExamplePack) -> dict[str, ExamplePack]:
    """Packs `pack` links with, and what they require: catalogue only, not installed."""
    found: dict[str, ExamplePack] = {}
    for pack_id in pack.link_targets:
        other = await _load(pack_id)
        found |= await _required(other)
        found[pack_id] = other
    return found


async def _install(world: World, pack_id: str) -> Any:  # noqa: ANN401
    return await InstallExamplePack(
        world.uow,
        InMemoryAccessGuard(),
        world.catalogue,
        world.presets,
        world.graph,
        world.collections,
        world.covers,
        InMemoryTypeSourceTarget(),
        views=world.views,
    ).handle(InstallExamplePackCommand(pack_id=pack_id), world.actor)


async def _uninstall(world: World, pack_id: str) -> Any:  # noqa: ANN401
    return await UninstallExamplePack(
        world.uow,
        InMemoryAccessGuard(),
        world.catalogue,
        world.presets,
        world.graph,
        world.collections,
        world.covers,
        views=world.views,
    ).handle(UninstallExamplePackCommand(pack_id=pack_id), world.actor)


async def _live_counts(world: World) -> list[int]:
    everyone = ContentFilter.everyone()
    counts = [
        len(
            (
                await world.graph_repos.node_types.list(
                    scope=everyone, page=PageRequest(limit=_LIMIT)
                )
            ).items
        ),
        len(
            (
                await world.graph_repos.edge_types.list(
                    scope=everyone, page=PageRequest(limit=_LIMIT)
                )
            ).items
        ),
        len(
            (
                await world.preset_repos.presets.list(
                    scope=ContentFilter.everyone(), page=PageRequest(limit=_LIMIT)
                )
            ).items
        ),
    ]
    counts.append(
        len(
            (
                await world.graph_repos.edges.list(
                    scope=ContentFilter.everyone(), page=PageRequest(limit=_LIMIT)
                )
            ).items
        )
    )
    counts.append(
        len(
            await world.graph_repos.nodes.list(
                scope=ContentFilter.everyone(), after=None, limit=_LIMIT
            )
        )
    )
    return [*counts, len(world.collections.collections)]


def _strings(value: Any) -> Iterator[str]:  # noqa: ANN401
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _texts(pack: ExamplePack) -> Iterator[tuple[str, str]]:
    """Yield (where, text) for every piece of prose in the pack."""
    for preset in pack.presets:
        yield (
            f"preset '{preset.ref}'",
            " ".join(_strings([preset.label, preset.description, preset.definition])),
        )
    for rel in pack.relationship_types:
        yield (
            f"relationship type '{rel.ref}'",
            " ".join(_strings([rel.label, rel.reverse_label, rel.description])),
        )
    for kind in pack.item_types:
        yield (
            f"item type '{kind.ref}'",
            " ".join(_strings([kind.label, kind.description])),
        )
    for item in pack.items:
        yield (
            f"item '{item.ref}'",
            " ".join(
                _strings([item.name, item.description, item.tags, item.attributes])
            ),
        )
    for c in pack.connections:
        yield (
            f"connection '{c.source_ref}' -> '{c.target_ref}'",
            " ".join(_strings(c.attributes)),
        )
    for collection in pack.collections:
        yield (
            f"collection '{collection.ref}'",
            " ".join(_strings([collection.name, collection.description])),
        )


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_installs_and_removes_cleanly(
    pack_id: str, make_world: MakeWorld
) -> None:
    """A pack installs, uninstalls to nothing, and installs again."""
    pack = await _load(pack_id)
    required = await _required(pack)
    linked = {k: v for k, v in (await _linked(pack)).items() if k not in required}
    world = make_world(*required.values(), *linked.values(), pack)
    for base_id in required:
        await _install(world, base_id)

    installed = await _install(world, pack_id)

    assert asdict(installed.created) == asdict(pack.counts), (
        f"{pack_id}: counts differ after install"
    )
    removed = await _uninstall(world, pack_id)
    assert removed.kept == (), f"{pack_id}: an untouched install kept {removed.kept}"
    for base_id in reversed(required):
        await _uninstall(world, base_id)
    assert await _live_counts(world) == [0] * 6, f"{pack_id}: entities remain"
    assert (
        await world.view_repos.views.list_every(scope=ContentFilter.everyone()) == []
    ), f"{pack_id}: views remain"
    for base_id in required:
        await _install(world, base_id)
    reinstalled = await _install(world, pack_id)
    assert asdict(reinstalled.created) == asdict(pack.counts), (
        f"{pack_id}: reinstall differs"
    )
    base_collections = sum(p.counts.collections for p in required.values())
    assert (await _live_counts(world))[-1] == (
        base_collections + pack.counts.collections
    ), f"{pack_id}: reinstall left the wrong number of collections"


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_has_connections_and_items_for_every_type(pack_id: str) -> None:
    """Every item type is used and the pack shows at least one connection."""
    pack = await _load(pack_id)

    assert pack.connections, f"{pack_id}: has no connections"
    used = {item.type_ref for item in pack.items}
    # A parent type may hold no items of its own when its subtypes do.
    used |= {kind.parent for kind in pack.item_types if kind.ref in used}
    for kind in pack.item_types:
        assert kind.ref in used, f"{pack_id}: item type '{kind.ref}' has no items"


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_collections_use_known_items_and_unique_names(pack_id: str) -> None:
    """Every collection member resolves and collection names are unique."""
    pack = await _load(pack_id)

    item_refs = {item.ref for item in pack.items}
    for base_id, base in (await _required(pack)).items():
        item_refs |= {f"{base_id}:{item.ref}" for item in base.items}
    for collection in pack.collections:
        for ref in collection.item_refs:
            assert ref in item_refs, f"{pack_id}: '{collection.ref}' names '{ref}'"
    names = [c.name for c in pack.collections]
    assert len(set(names)) == len(names), f"{pack_id}: duplicate collection name"


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_views_name_what_the_pack_has(pack_id: str) -> None:
    """A slug or key no type has would save a view that shows nothing."""
    pack = await _load(pack_id)
    packs = [pack, *(await _required(pack)).values()]
    # A subtype has its parent's fields too; a parent is always in the same pack.
    fields_of: dict[str, dict[str, Any]] = {}
    for p in packs:
        by_ref = {t.ref: t for t in p.item_types}
        for t in p.item_types:
            parent = by_ref.get(t.parent) if t.parent is not None else None
            fields_of[t.slug] = {**_fields(parent), **_fields(t)}
    connections = {t.slug for p in packs for t in p.relationship_types}
    names = [v.name for v in pack.views]
    assert len(set(names)) == len(names), f"{pack_id}: duplicate view name"
    for view in pack.views:
        where = f"{pack_id}: view '{view.ref}'"
        setup = dict(view.setup)
        assert setup.get("type") in (None, *fields_of), f"{where} type"
        fields = fields_of.get(setup.get("type") or "", {})
        assert setup.get("connection") in (None, *connections), f"{where} connection"
        lanes = setup.get("lanes") or {}
        assert lanes.get("relationship") in (None, *connections), f"{where} lanes"
        if view.kind == "timeline" and "field" in setup:
            assert setup["field"]["key"] in fields, f"{where} date field"
        if view.kind == "map":
            kinds = {_kind(f) for f in fields.values()}
            assert "location" in kinds, f"{where} shows a type with no location"


def _fields(item_type: BundleItemType | None) -> dict[str, Any]:
    schema = item_type.attributes_schema if item_type is not None else None
    return dict((schema or {}).get("properties", {}))


def _kind(field: dict[str, Any]) -> str | None:
    kind = field.get("x-menagerist", {}).get("kind")
    return kind if isinstance(kind, str) else None


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_descriptions_are_filled_in(pack_id: str) -> None:
    """The index entry, item types and relationship types all have descriptions."""
    summaries = {s.id: s for s in await FilePackCatalogue().list_packs()}
    pack = await _load(pack_id)

    assert summaries[pack_id].description.strip(), f"{pack_id}: index description"
    for kind in pack.item_types:
        assert (kind.description or "").strip(), f"{pack_id}: item type '{kind.ref}'"
    for rel in pack.relationship_types:
        assert (rel.description or "").strip(), (
            f"{pack_id}: relationship type '{rel.ref}'"
        )


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_presets_are_used_and_names_are_unique(pack_id: str) -> None:
    """Every preset is referenced by a schema; names are unique within a type."""
    pack = await _load(pack_id)

    used: set[str] = set()
    for schema in (
        *(t.attributes_schema for t in pack.item_types),
        *(t.attributes_schema for t in pack.relationship_types),
    ):
        used |= preset_refs(schema)
    for preset in pack.presets:
        assert preset.ref in used, f"{pack_id}: preset '{preset.ref}' is unused"
    seen: set[tuple[str, str]] = set()
    for item in pack.items:
        key = (item.type_ref or "", item.name)
        assert key not in seen, f"{pack_id}: duplicate name '{item.name}'"
        seen.add(key)


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_slugs_are_prefixed_with_the_pack_id(pack_id: str) -> None:
    """Type slugs start with the pack id, so packs never clash with user types."""
    pack = await _load(pack_id)

    slugs = [t.slug for t in pack.item_types]
    slugs += [t.slug for t in pack.relationship_types]
    for slug in slugs:
        assert slug.startswith(f"{pack_id}-"), f"{pack_id}: slug '{slug}'"


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_text_uses_british_spelling(pack_id: str) -> None:
    """No obviously American spellings in any text."""
    pack = await _load(pack_id)

    for where, text in _texts(pack):
        match = _AMERICAN.search(text)
        assert match is None, f"{pack_id}: {where} uses '{match and match.group()}'"


def _schema_problems(
    owner: str, schema: dict[str, Any] | None, attributes: dict[str, Any]
) -> Iterator[str]:
    """Yield what is wrong with `attributes` against `schema`."""
    if not attributes:
        return
    if schema is None:
        yield f"{owner} has attributes but its type has no schema"
        return
    unknown = set(attributes) - set(schema.get("properties", {}))
    for key in sorted(unknown):
        yield f"{owner} sets '{key}', which its type does not define"
    for error in Draft202012Validator(schema).iter_errors(attributes):
        yield f"{owner}: {error.message}"


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_type_schemas_are_valid_json_schemas(pack_id: str) -> None:
    """Every item and relationship type schema is itself a valid JSON Schema."""
    pack = await _load(pack_id)

    schemas = [
        *(t.attributes_schema for t in pack.item_types),
        *(t.attributes_schema for t in pack.relationship_types),
    ]
    for schema in schemas:
        if schema is not None:
            Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("pack_id", _PACK_IDS)
async def test_pack_attributes_match_their_type_schemas(pack_id: str) -> None:
    """Item and connection values use keys their type defines and pass its schema."""
    pack = await _load(pack_id)
    item_schemas = {t.ref: t.attributes_schema for t in pack.item_types}
    rel_schemas = {t.ref: t.attributes_schema for t in pack.relationship_types}
    for base_id, base in (await _required(pack)).items():
        item_schemas |= {
            f"{base_id}:{t.ref}": t.attributes_schema for t in base.item_types
        }
        rel_schemas |= {
            f"{base_id}:{t.ref}": t.attributes_schema for t in base.relationship_types
        }

    # A subtype's items may set the fields it takes from its parent type.
    parents = {t.ref: t.parent for t in pack.item_types if t.parent}
    for ref, parent in parents.items():
        own = item_schemas[ref] or {}
        inherited = (item_schemas[parent] or {}).get("properties", {})
        item_schemas[ref] = {
            **own,
            "properties": {**inherited, **own.get("properties", {})},
        }

    problems: list[str] = []
    for item in pack.items:
        schema = item_schemas[item.type_ref or ""]
        if item.extra_schema:
            properties = {
                **((schema or {}).get("properties", {})),
                **item.extra_schema.get("properties", {}),
            }
            schema = {**(schema or {}), "properties": properties}
        problems += _schema_problems(f"item '{item.ref}'", schema, item.attributes)
    for c in pack.connections:
        owner = f"connection '{c.source_ref}' -> '{c.target_ref}'"
        problems += _schema_problems(owner, rel_schemas[c.type_ref], c.attributes)

    assert not problems, f"{pack_id}: " + "; ".join(problems)
