import datetime as dt
import uuid
from typing import TYPE_CHECKING, Any

import pytest
import time_machine

from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.presets.application.list_presets import ListPresets, ListPresetsQuery
from app.modules.presets.domain.errors import PresetNotFoundError
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.application.bundle_files import (
    BundleFileRequest,
    CollectionExportOptions,
    CollectionExportOptionsQuery,
    ExportBundle,
    ExportBundleQuery,
    GetCollectionExportOptions,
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
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
VERSION = "0.2026.12.0"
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


def _targets(shared: Shared, actor: Actor) -> tuple[Any, Any, Any]:
    t = shared.targets(actor)
    return t.presets, t.graph, t.collections


def _plan(shared: Shared, actor: Actor) -> PlanBundleImport:
    t = shared.targets(actor)
    return PlanBundleImport(GUARD, CODECS, t.presets, t.graph, t.collections, VERSION)


def _import(shared: Shared, actor: Actor) -> ImportBundle:
    t = shared.targets(actor)
    return ImportBundle(GUARD, CODECS, t.presets, t.graph, t.collections, VERSION)


def _export(shared: Shared, actor: Actor) -> ExportBundle:
    t = shared.targets(actor)
    return ExportBundle(GUARD, CODECS, t.presets, t.graph, t.collections, VERSION)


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


async def test_more_items_than_a_small_bundle_hold_export_and_import_again(
    shared: Shared,
) -> None:
    """A search's matches are not held to an example pack's limit, out or in."""
    many = MAX_ITEMS + 1
    data = {
        "format": "menagerist-bundle",
        "version": 3,
        "items": [{"ref": f"i{n}", "name": f"Item {n}"} for n in range(many)],
    }
    await _import(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(item_query={"v": 1, "where": None}), ALICE
    )
    replan = await _plan(shared, BOB).handle(BundleFileRequest(data=exported), BOB)

    assert len(exported["items"]) == many
    assert not replan.blockers


async def test_a_search_exports_the_items_it_finds_and_only_the_persons_own(
    shared: Shared,
) -> None:
    """The matches of a query come with the ones asked for by id, and never twice."""
    data = {
        "format": "menagerist-bundle",
        "version": 3,
        "items": [{"ref": n, "name": f"{n} blue"} for n in "abc"]
        + [{"ref": "d", "name": "d red"}],
    }
    await _import(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)
    await _import(shared, BOB).handle(BundleFileRequest(data=data), BOB)
    mine = await shared.graph_repos.nodes.list(
        scope=ContentFilter.of(ALICE.id), after=None, limit=10
    )
    first = next(n for n in mine if n.name == "a blue")
    blue = {"v": 1, "where": {"op": "and", "children": [{"kind": "text", "q": "blue"}]}}

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(item_ids=[first.id], item_query=blue), ALICE
    )

    assert sorted(i["name"] for i in exported["items"]) == [
        "a blue",
        "b blue",
        "c blue",
    ]


async def test_an_export_says_when_and_by_which_version_it_was_made(
    shared: Shared,
) -> None:
    """The file records the time and the app version, and a plan reports them."""
    await _import(shared, ALICE).handle(BundleFileRequest(data=FILE), ALICE)
    ids = await _ids(shared, ALICE)

    with time_machine.travel(dt.datetime(2026, 12, 23, 9, 30, tzinfo=dt.UTC)):
        exported = await _export(shared, ALICE).handle(
            ExportBundleQuery(preset_ids=ids), ALICE
        )
    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=exported), ALICE)

    assert exported["exported_at"] == "2026-12-23T09:30:00+00:00"
    assert exported["app_version"] == VERSION
    assert plan.made_at == dt.datetime(2026, 12, 23, 9, 30, tzinfo=dt.UTC)
    assert plan.made_by_version == VERSION
    assert not plan.made_by_newer_version


async def test_a_file_without_a_date_or_version_still_plans(shared: Shared) -> None:
    """An older file has neither, and nothing is reported or warned about."""
    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=FILE), ALICE)

    assert plan.made_at is None
    assert plan.made_by_version is None
    assert not plan.made_by_newer_version


@pytest.mark.parametrize(
    ("made_by", "newer"),
    [
        ("0.2027.1.0", True),
        ("0.2026.12.1.dev3", True),
        ("0.2026.12.0", False),
        ("0.2026.11.0", False),
        ("not a version", False),
    ],
)
async def test_a_file_from_a_newer_version_is_flagged(
    shared: Shared, made_by: str, newer: bool
) -> None:
    """Only a file from a later release than this one gets the warning."""
    data = {**FILE, "app_version": made_by}

    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)

    assert plan.made_by_newer_version is newer


@pytest.mark.parametrize("bad", ["yesterday", 12, "", None])
async def test_an_unreadable_date_is_ignored(shared: Shared, bad: object) -> None:
    """A date that cannot be read is dropped, since nothing depends on it."""
    data = {**FILE, "exported_at": bad}

    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)

    assert plan.made_at is None


@pytest.mark.parametrize("bad", [12, "", "x" * 65, None])
async def test_an_unusable_version_is_ignored(shared: Shared, bad: object) -> None:
    """A version that is not short text is dropped."""
    data = {**FILE, "app_version": bad}

    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)

    assert plan.made_by_version is None


async def test_a_date_with_no_zone_is_read_as_utc(shared: Shared) -> None:
    """A naive timestamp is taken to be UTC."""
    data = {**FILE, "exported_at": "2026-12-23T09:30:00"}

    plan = await _plan(shared, ALICE).handle(BundleFileRequest(data=data), ALICE)

    assert plan.made_at == dt.datetime(2026, 12, 23, 9, 30, tzinfo=dt.UTC)


BLUE = {"v": 1, "where": {"op": "and", "children": [{"kind": "text", "q": "blue"}]}}
ITEMS_AND_SHELVES: dict[str, Any] = {
    "format": "menagerist-bundle",
    "version": 3,
    "items": [{"ref": n, "name": f"{n} blue"} for n in "ab"]
    + [{"ref": "c", "name": "c red"}],
    "collections": [
        {"ref": "smart", "name": "Blue", "definition": BLUE},
        {"ref": "manual", "name": "Just a", "item_refs": ["a"]},
    ],
}


async def _collection_ids(shared: Shared, actor: Actor) -> dict[str, uuid.UUID]:
    page = await shared.collection_repos.collections.list(
        scope=ContentFilter.of(actor.id), page=PageRequest(limit=10)
    )
    return {c.name: c.id for c in page.items}


async def test_a_smart_collection_can_be_exported_as_a_snapshot(shared: Shared) -> None:
    """A snapshot is a manual collection of what it holds now, with those items."""
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    ids = await _collection_ids(shared, ALICE)

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(snapshot_collection_ids=[ids["Blue"]]), ALICE
    )

    [shelf] = exported["collections"]
    assert shelf["name"] == "Blue"
    assert shelf["definition"] is None
    assert sorted(i["name"] for i in exported["items"]) == ["a blue", "b blue"]
    assert sorted(shelf["item_refs"]) == sorted(i["ref"] for i in exported["items"])


async def test_a_snapshot_of_a_manual_collection_is_the_collection(
    shared: Shared,
) -> None:
    """A manual collection has nothing to freeze, so it goes as it is."""
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    ids = await _collection_ids(shared, ALICE)

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(snapshot_collection_ids=[ids["Just a"]]), ALICE
    )

    [shelf] = exported["collections"]
    assert len(shelf["item_refs"]) == 1


async def test_a_collection_is_not_both_as_it_is_and_a_snapshot(
    shared: Shared,
) -> None:
    """Asking for one collection both ways is refused."""
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    ids = await _collection_ids(shared, ALICE)

    with pytest.raises(InvalidBundleError, match="not both"):
        await _export(shared, ALICE).handle(
            ExportBundleQuery(
                collection_ids=[ids["Blue"]], snapshot_collection_ids=[ids["Blue"]]
            ),
            ALICE,
        )


async def _pointing_collection(
    shared: Shared, actor: Actor, at: uuid.UUID
) -> uuid.UUID:
    """A smart collection defined by another collection, which no file can carry."""
    pointing = BundleCollection(
        ref="pointing",
        name="Pointing",
        definition={
            "v": 1,
            "where": {
                "op": "and",
                "children": [{"kind": "collection", "mode": "any", "in": [str(at)]}],
            },
        },
    )
    await shared.targets(actor).collections.create_collection(pointing, item_ids=[])
    return (await _collection_ids(shared, actor))["Pointing"]


async def test_a_collection_that_cannot_travel_says_to_export_a_snapshot(
    shared: Shared,
) -> None:
    """The refusal names the way out."""
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    at = (await _collection_ids(shared, ALICE))["Just a"]
    pointing = await _pointing_collection(shared, ALICE, at)

    with pytest.raises(InvalidBundleError, match="snapshot of what it holds now"):
        await _export(shared, ALICE).handle(
            ExportBundleQuery(collection_ids=[pointing]), ALICE
        )


async def test_the_options_say_what_each_kind_of_collection_can_do(
    shared: Shared,
) -> None:
    """A manual collection has one way, a smart one two, and one says why not."""
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    ids = await _collection_ids(shared, ALICE)
    pointing = await _pointing_collection(shared, ALICE, ids["Just a"])
    use_case = GetCollectionExportOptions(
        GUARD, CODECS, *_targets(shared, ALICE), VERSION
    )

    async def options(collection_id: uuid.UUID) -> CollectionExportOptions:
        return await use_case.handle(
            CollectionExportOptionsQuery(collection_id=collection_id), ALICE
        )

    assert await options(ids["Just a"]) == CollectionExportOptions(smart=False)
    assert await options(ids["Blue"]) == CollectionExportOptions(smart=True)
    assert await options(pointing) == CollectionExportOptions(
        smart=True, definition_problem="a collection condition cannot be in a bundle"
    )


async def test_another_persons_collection_has_no_export_options(
    shared: Shared,
) -> None:
    """A collection that is not the person's own is not found."""
    await _import(shared, BOB).handle(BundleFileRequest(data=ITEMS_AND_SHELVES), BOB)
    theirs = (await _collection_ids(shared, BOB))["Blue"]
    use_case = GetCollectionExportOptions(
        GUARD, CODECS, *_targets(shared, ALICE), VERSION
    )

    with pytest.raises(NotFoundError):
        await use_case.handle(CollectionExportOptionsQuery(collection_id=theirs), ALICE)


async def test_a_collection_that_cannot_travel_exports_as_a_snapshot(
    shared: Shared,
) -> None:
    """A condition on another collection is read now, so the items travel instead."""
    # The in-memory graph answers a collection condition from what it is told.
    answers = InMemoryExternalConditions()
    shared.graph_repos = build_in_memory_graph_repos(
        external=answers, definitions=answers
    )
    await _import(shared, ALICE).handle(
        BundleFileRequest(data=ITEMS_AND_SHELVES), ALICE
    )
    at = (await _collection_ids(shared, ALICE))["Just a"]
    pointing = await _pointing_collection(shared, ALICE, at)
    mine = await shared.graph_repos.nodes.list(
        scope=ContentFilter.of(ALICE.id), after=None, limit=10
    )
    answers.add_collection(
        at, owner_id=ALICE.id, members=[n.id for n in mine if n.name == "a blue"]
    )

    exported = await _export(shared, ALICE).handle(
        ExportBundleQuery(snapshot_collection_ids=[pointing]), ALICE
    )
    plan = await _plan(shared, BOB).handle(BundleFileRequest(data=exported), BOB)

    [shelf] = exported["collections"]
    assert shelf["definition"] is None
    assert [i["name"] for i in exported["items"]] == ["a blue"]
    assert plan.ready
