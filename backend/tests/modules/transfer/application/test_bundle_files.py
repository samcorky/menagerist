import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.presets.application.list_presets import ListPresets, ListPresetsQuery
from app.modules.presets.domain.errors import PresetNotFoundError
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.application.bundle_files import (
    BundleFileRequest,
    ExportBundle,
    ExportBundleQuery,
    ImportBundle,
    PlanBundleImport,
)
from app.modules.transfer.application.codecs import CodecRegistry
from app.modules.transfer.domain.bundle import MAX_ITEMS, BundleCollection
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import InvalidBundleError, UnknownFormatError
from app.modules.transfer.domain.plan import PlanAction
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
CODECS = CodecRegistry([MenageristBundleCodec()])
FILE: dict[str, Any] = {
    "format": "menagerist-bundle",
    "version": 1,
    "presets": [
        {
            "ref": "grades",
            "kind": "choice_list",
            "label": "Grades",
            "definition": {"options": ["Mint", "Good"]},
        }
    ],
}


def _plan(shared: Shared, actor: Actor) -> PlanBundleImport:
    t = shared.targets(actor)
    return PlanBundleImport(GUARD, CODECS, t.presets, t.graph, t.collections)


def _import(shared: Shared, actor: Actor) -> ImportBundle:
    t = shared.targets(actor)
    return ImportBundle(GUARD, CODECS, t.presets, t.graph, t.collections)


def _export(shared: Shared, actor: Actor) -> ExportBundle:
    t = shared.targets(actor)
    return ExportBundle(GUARD, CODECS, t.presets, t.graph, t.collections)


async def _ids(shared: Shared, actor: Actor) -> list[uuid.UUID]:
    presets = (
        await ListPresets(shared.preset_repos, GUARD).handle(ListPresetsQuery(), actor)
    ).items
    return [p.id for p in presets]


async def test_planning_writes_nothing_and_importing_follows_it(
    shared: Shared,
) -> None:
    """The dry run says `create`; importing creates it; then it is `unchanged`."""
    request = BundleFileRequest(data=FILE)

    before = await _plan(shared, ALICE).handle(request, ALICE)
    again = await _plan(shared, ALICE).handle(request, ALICE)
    applied = await _import(shared, ALICE).handle(request, ALICE)
    after = await _plan(shared, ALICE).handle(request, ALICE)

    assert [e.action for e in before.entities] == [PlanAction.CREATE]
    assert [e.action for e in again.entities] == [PlanAction.CREATE]
    assert applied.created[EntityKind.PRESET] == 1
    assert [e.action for e in after.entities] == [PlanAction.UNCHANGED]


async def test_an_export_names_presets_by_id_and_imports_as_unchanged(
    shared: Shared,
) -> None:
    """An exported file uses each preset's id as its ref, and imports cleanly."""
    await _import(shared, ALICE).handle(BundleFileRequest(data=FILE), ALICE)
    ids = await _ids(shared, ALICE)

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(preset_ids=ids), ALICE
    )
    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=exported), ALICE)

    assert exported["format"] == "menagerist-bundle"
    assert [p["ref"] for p in exported["presets"]] == [str(i) for i in ids]
    assert [p["label"] for p in exported["presets"]] == ["Grades"]
    assert [e.action for e in plan.entities] == [PlanAction.UNCHANGED]


async def test_another_persons_preset_cannot_be_exported(shared: Shared) -> None:
    """Bob exporting Alice's preset reads as a missing one."""
    await _import(shared, ALICE).handle(BundleFileRequest(data=FILE), ALICE)
    ids = await _ids(shared, ALICE)

    with pytest.raises(PresetNotFoundError):
        await _export(shared, BOB).handle(ExportBundleQuery(preset_ids=ids), BOB)


async def test_an_unknown_format_is_refused_both_ways(shared: Shared) -> None:
    """No codec for the format refuses the import and the export."""
    with pytest.raises(UnknownFormatError):
        await _plan(shared, ALICE).handle(
            BundleFileRequest(data={**FILE, "format": "menagerist-presets"}), ALICE
        )
    with pytest.raises(UnknownFormatError):
        await _export(shared, ALICE).handle(
            ExportBundleQuery(preset_ids=[uuid.uuid7()], format="csv"), ALICE
        )


async def test_an_export_gives_each_place_only_as_precisely_as_its_field(
    shared: Shared,
) -> None:
    """Items and connections leave with their places rounded and unnamed."""
    spot = {
        "type": "object",
        "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}},
        "x-menagerist": {"kind": "location", "precision": "1km"},
    }
    schema = {"type": "object", "properties": {"spot": spot}}
    home = {"lat": 51.507351, "lon": -0.127758, "label": "Home"}
    data = {
        "format": "menagerist-bundle",
        "version": 3,
        "presets": [],
        "item_types": [
            {"ref": "t", "slug": "find", "label": "Find", "attributes_schema": schema}
        ],
        "relationship_types": [
            {"ref": "r", "slug": "near", "label": "Near", "attributes_schema": schema}
        ],
        "items": [
            {"ref": "a", "name": "A", "type_ref": "t", "attributes": {"spot": home}},
            {
                "ref": "b",
                "name": "B",
                "attributes": {"mine": home},
                "extra_schema": {"type": "object", "properties": {"mine": spot}},
            },
        ],
        "connections": [
            {
                "source_ref": "a",
                "target_ref": "b",
                "type_ref": "r",
                "attributes": {"spot": home},
            }
        ],
    }
    await _import(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)
    made = await shared.graph_repos.nodes.list(
        scope=ContentFilter.of(ALICE.id), after=None, limit=10
    )

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(item_ids=[node.id for node in made]), ALICE
    )

    rounded = {"lat": 51.51, "lon": -0.13}
    assert sorted(
        (i["name"], *i["attributes"].values()) for i in exported["items"]
    ) == [("A", rounded), ("B", rounded)]
    assert [c["attributes"] for c in exported["connections"]] == [{"spot": rounded}]


class _BigCollection:
    """A collection target whose one collection holds more items than a file can."""

    async def read_collections(
        self,
        collection_ids: Any,  # noqa: ANN401
    ) -> list[BundleCollection]:
        return [
            BundleCollection(
                ref=str(collection_ids[0]),
                name="Everything",
                item_refs=tuple(str(uuid.uuid7()) for _ in range(MAX_ITEMS + 1)),
            )
        ]


async def test_a_collection_with_too_many_items_is_refused_before_reading(
    shared: Shared,
) -> None:
    """The cap counts the items a collection brings, before any are read."""
    t = shared.targets(ALICE)
    export = ExportBundle(GUARD, CODECS, t.presets, t.graph, _BigCollection())  # type: ignore[arg-type]

    with pytest.raises(InvalidBundleError, match="at most 500 items"):
        await export.handle(ExportBundleQuery(collection_ids=[uuid.uuid7()]), ALICE)
