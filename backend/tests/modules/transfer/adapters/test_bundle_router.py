import uuid
from typing import TYPE_CHECKING, Any

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.transfer_targets import (
    get_collection_pack_target,
    get_graph_pack_target,
    get_preset_pack_target,
)
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.presets.adapters.api.dependencies import get_preset_repos
from app.modules.transfer.domain.bundle import (
    BundleCollection,
    BundleConnection,
    BundleItem,
    BundleItemType,
    BundlePreset,
    BundleRelationshipType,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from fastapi import FastAPI

    from tests.modules.conftest import Shared, Targets

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
FILE: dict[str, Any] = {
    "format": "menagerist-bundle",
    "version": 1,
    "presets": [
        {
            "ref": "grades",
            "kind": "choice_list",
            "label": "Condition grades",
            "description": None,
            "definition": {"options": ["Mint", "Good"]},
        }
    ],
}


def _client(shared: Shared, actor: Actor = ALICE) -> TestClient:
    app: FastAPI = create_app()
    targets = shared.targets(actor)
    app.dependency_overrides[get_preset_pack_target] = lambda: targets.presets
    app.dependency_overrides[get_graph_pack_target] = lambda: targets.graph
    app.dependency_overrides[get_collection_pack_target] = lambda: targets.collections
    app.dependency_overrides[get_preset_repos] = lambda: shared.preset_repos
    app.dependency_overrides[get_current_actor] = lambda: actor
    return TestClient(app)


def test_plan_import_and_export_round_trip(shared: Shared) -> None:
    """Plan, import, export, then plan the export: it is all unchanged."""
    client = _client(shared)

    plan = client.post("/api/v1/bundles/import/plan", json=FILE)
    first = client.post("/api/v1/bundles/import", json=FILE)
    second = client.post("/api/v1/bundles/import", json=FILE)
    ids = [p["id"] for p in client.get("/api/v1/presets").json()]
    exported = client.post("/api/v1/bundles/export", json={"preset_ids": ids})
    replanned = client.post("/api/v1/bundles/import/plan", json=exported.json())

    assert plan.status_code == 200
    assert plan.json() == {
        "ready": True,
        "blockers": [],
        "entities": [
            {
                "kind": "preset",
                "ref": "grades",
                "label": "Condition grades",
                "action": "create",
                "reason": None,
                "matched_id": None,
                "matched_name": None,
                "changed": [],
                "kept": [],
                "source_key": None,
                "deleted": False,
                "namesake_id": None,
                "namesake_name": None,
            }
        ],
        "made_at": None,
        "made_by_version": None,
        "made_by_newer_version": False,
    }
    assert first.json() == {
        "created": 1,
        "skipped": 0,
        "presets_created": 1,
        "presets_skipped": 0,
    }
    assert (second.json()["created"], second.json()["skipped"]) == (0, 1)
    assert exported.status_code == 200
    body = exported.json()
    assert (body["format"], body["version"]) == ("menagerist-bundle", 3)
    assert (body["relationship_types"], body["item_types"]) == ([], [])
    assert [p["ref"] for p in body["presets"]] == ids
    assert [e["action"] for e in replanned.json()["entities"]] == ["unchanged"]
    # The file says when and by which version it was made, and imports with that.
    assert body["exported_at"].endswith("+00:00")
    assert body["app_version"]
    assert replanned.json()["made_at"] is not None
    assert replanned.json()["made_by_version"] == body["app_version"]


def test_a_bad_file_is_refused_before_anything_is_made(shared: Shared) -> None:
    """An unknown format or a bad preset is a 400 problem; a missing field is 422."""
    client = _client(shared)
    mystery = {**FILE["presets"][0], "kind": "mystery"}

    unknown = client.post(
        "/api/v1/bundles/import", json={**FILE, "format": "menagerist-presets"}
    )
    invalid = client.post(
        "/api/v1/bundles/import/plan", json={**FILE, "presets": [mystery]}
    )
    incomplete = client.post(
        "/api/v1/bundles/import", json={**FILE, "presets": [{"ref": "x"}]}
    )

    assert unknown.status_code == 400
    assert unknown.json()["title"] == "UnknownFormatError"
    assert invalid.status_code == 400
    assert invalid.json()["title"] == "InvalidPresetDefinitionError"
    assert incomplete.status_code == 422
    assert client.get("/api/v1/presets").json() == []


def test_export_needs_something_to_export(shared: Shared) -> None:
    """An export with no ids is refused, and a missing id is a 404."""
    client = _client(shared)

    nothing = client.post("/api/v1/bundles/export", json={})
    assert nothing.status_code == 400
    assert nothing.json()["title"] == "InvalidBundleError"
    missing = client.post(
        "/api/v1/bundles/export", json={"preset_ids": [str(uuid.uuid7())]}
    )
    assert missing.status_code == 404


_RECORD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "condition": {
            "type": "string",
            "title": "Condition",
            "x-menagerist": {"kind": "choice", "list": {"$preset": "grades"}},
        }
    },
}


async def test_an_item_type_travels_with_the_lists_it_uses(shared: Shared) -> None:
    """Exporting a type brings its list; another person imports both, and only once."""
    alice = shared.targets(ALICE)
    preset = await alice.presets.ensure(
        [
            BundlePreset(
                ref="grades",
                kind="choice_list",
                label="Condition grades",
                definition={"options": ["Mint", "Good"]},
            )
        ]
    )
    record = await alice.graph.create_item_type(
        BundleItemType(
            ref="record",
            slug="record",
            label="Record",
            attributes_schema=_RECORD_SCHEMA,
            icon="disc",
            colour="blue",
        ),
        {"grades": preset[0].entity_id},
    )
    wrote = await alice.graph.create_relationship_type(
        BundleRelationshipType(
            ref="wrote", slug="wrote", label="Wrote", reverse_label="Written by"
        ),
        {},
    )
    list_id = str(preset[0].entity_id)

    exported = _client(shared).post(
        "/api/v1/bundles/export",
        json={
            "item_type_ids": [str(record.entity_id)],
            "relationship_type_ids": [str(wrote.entity_id)],
        },
    )

    assert exported.status_code == 200
    file = exported.json()
    assert file["version"] == 3
    assert [p["ref"] for p in file["presets"]] == [list_id]
    assert [t["ref"] for t in file["item_types"]] == [str(record.entity_id)]
    assert file["item_types"][0]["attributes_schema"]["properties"]["condition"][
        "x-menagerist"
    ]["list"] == {"$preset": list_id}
    assert file["relationship_types"][0]["reverse_label"] == "Written by"

    bob = _client(shared, BOB)
    plan = bob.post("/api/v1/bundles/import/plan", json=file)
    first = bob.post("/api/v1/bundles/import", json=file)
    second = bob.post("/api/v1/bundles/import", json=file)

    assert [(e["kind"], e["action"]) for e in plan.json()["entities"]] == [
        ("preset", "create"),
        ("relationship_type", "create"),
        ("item_type", "create"),
    ]
    assert first.json()["created"] == 3
    assert second.json()["created"] == 0
    bobs = shared.targets(BOB)
    assert await bobs.graph.slug_taken(EntityKind.ITEM_TYPE, "record")
    assert len(await bobs.presets.existing(_presets_in(file))) == 1


def _presets_in(file: dict[str, Any]) -> list[BundlePreset]:
    """The presets of an exported file, as bundle presets."""
    return [
        BundlePreset(
            ref=p["ref"], kind=p["kind"], label=p["label"], definition=p["definition"]
        )
        for p in file["presets"]
    ]


async def _alices_records(shared: Shared) -> tuple[list[uuid.UUID], uuid.UUID]:
    """Alice's record type, two records joined by a connection, and an untyped item.

    Also an item outside the export that one record is joined to. Returns the ids
    of the three items to export and the id of the one left out.
    """
    alice = shared.targets(ALICE)
    preset = await alice.presets.ensure(
        [
            BundlePreset(
                ref="grades",
                kind="choice_list",
                label="Condition grades",
                definition={"options": ["Mint", "Good"]},
            )
        ]
    )
    await alice.graph.create_item_type(
        BundleItemType(
            ref="record",
            slug="record",
            label="Record",
            attributes_schema=_RECORD_SCHEMA,
        ),
        {"grades": preset[0].entity_id},
    )
    await alice.graph.create_relationship_type(
        BundleRelationshipType(ref="by", slug="by", label="By"), {}
    )
    made = [
        await alice.graph.create_item(
            BundleItem(
                ref=name,
                name=name,
                attributes={"condition": "Mint"},
                tags=("jazz",),
            ),
            type_slug="record",
        )
        for name in ("Blue", "Love")
    ]
    loose = await alice.graph.create_item(
        BundleItem(ref="loose", name="Loose end"), type_slug=None
    )
    outside = await alice.graph.create_item(
        BundleItem(ref="out", name="Elsewhere"), type_slug=None
    )
    a, b = made[0].entity_id, made[1].entity_id
    for source, target in ((a, b), (a, outside.entity_id)):
        await alice.graph.create_connection(
            BundleConnection(source_ref="s", target_ref="t", type_ref="by"),
            source_id=source,
            target_id=target,
            type_slug="by",
        )
    return [a, b, loose.entity_id], outside.entity_id


def _export_items(shared: Shared, ids: list[uuid.UUID]) -> dict[str, Any]:
    response = _client(shared).post(
        "/api/v1/bundles/export", json={"item_ids": [str(i) for i in ids]}
    )
    assert response.status_code == 200
    file: dict[str, Any] = response.json()
    return file


async def test_items_travel_with_their_type_and_connections(shared: Shared) -> None:
    """Exporting items brings their type, its list and the connections between them."""
    ids, outside = await _alices_records(shared)

    file = _export_items(shared, ids)

    assert [(i["name"], i["tags"]) for i in file["items"]] == [
        ("Blue", ["jazz"]),
        ("Love", ["jazz"]),
        ("Loose end", []),
    ]
    type_ref = file["item_types"][0]["ref"]
    assert [i["type_ref"] for i in file["items"]] == [type_ref, type_ref, None]
    assert [(c["source_ref"], c["target_ref"]) for c in file["connections"]] == [
        (str(ids[0]), str(ids[1]))
    ]
    assert str(outside) not in {i["ref"] for i in file["items"]}
    assert [t["slug"] for t in file["relationship_types"]] == ["by"]
    assert [p["label"] for p in file["presets"]] == ["Condition grades"]

    bob = _client(shared, BOB)
    plan = bob.post("/api/v1/bundles/import/plan", json=file)
    imported = bob.post("/api/v1/bundles/import", json=file)

    assert plan.json()["ready"] is True
    kinds = [e["kind"] for e in plan.json()["entities"]]
    assert (kinds.count("item"), kinds.count("connection")) == (3, 1)
    assert imported.status_code == 200
    assert imported.json()["created"] == 7


async def test_a_pair_connected_twice_keeps_both_connections(shared: Shared) -> None:
    """The second of a pair is marked, so importing makes it too, not skips it."""
    ids, _ = await _alices_records(shared)
    await _alice_targets(shared).graph.create_connection(
        BundleConnection(source_ref="s", target_ref="t", type_ref="by"),
        source_id=ids[0],
        target_id=ids[1],
        type_slug="by",
    )

    file = _export_items(shared, ids)

    assert [c.get("again", False) for c in file["connections"]] == [False, True]
    bob = _client(shared, BOB)
    plan = bob.post("/api/v1/bundles/import/plan", json=file)
    imported = bob.post("/api/v1/bundles/import", json=file)
    assert plan.json()["ready"] is True
    kinds = [e["kind"] for e in plan.json()["entities"]]
    assert kinds.count("connection") == 2
    assert imported.status_code == 200


_SMART: dict[str, Any] = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "type", "in": ["record"]}]},
}


async def _alices_collections(
    shared: Shared,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, list[uuid.UUID]]:
    """Make a manual, a portable smart and an unportable smart collection."""
    ids, outside = await _alices_records(shared)
    collections = _alice_targets(shared).collections
    manual = await collections.create_collection(
        BundleCollection(ref="m", name="Jazz", description="Blue notes"),
        item_ids=[ids[0], ids[1]],
    )
    smart = await collections.create_collection(
        BundleCollection(
            ref="s",
            name="Records",
            definition=_SMART,
        ),
        item_ids=[],
    )
    tied = await collections.create_collection(
        BundleCollection(
            ref="t",
            name="Tied to one",
            definition={
                "v": 1,
                "where": {
                    "op": "and",
                    "children": [
                        {
                            "kind": "connection",
                            "mode": "to",
                            "relationship": "by",
                            "direction": "out",
                            "item": str(outside),
                        }
                    ],
                },
            },
        ),
        item_ids=[],
    )
    return manual.entity_id, smart.entity_id, tied.entity_id, ids


def _alice_targets(shared: Shared) -> Targets:
    return shared.targets(ALICE)


async def test_a_collection_travels_with_its_items_and_imports(shared: Shared) -> None:
    """A manual collection brings its items; a smart one keeps its conditions."""
    manual, smart, _, ids = await _alices_collections(shared)

    response = _client(shared).post(
        "/api/v1/bundles/export",
        json={"collection_ids": [str(manual), str(smart)]},
    )

    assert response.status_code == 200
    file = response.json()
    assert [(c["name"], c["item_refs"]) for c in file["collections"]] == [
        ("Jazz", [str(i) for i in sorted(ids[:2])]),
        ("Records", []),
    ]
    assert file["collections"][1]["definition"] == _SMART
    assert {i["ref"] for i in file["items"]} == {str(i) for i in ids[:2]}
    assert [t["slug"] for t in file["item_types"]] == ["record"]

    bob = _client(shared, BOB)
    plan = bob.post("/api/v1/bundles/import/plan", json=file)
    imported = bob.post("/api/v1/bundles/import", json=file)

    assert plan.json()["ready"] is True
    assert imported.status_code == 200
    kinds = [e["kind"] for e in plan.json()["entities"]]
    assert kinds.count("collection") == 2
    listed = await _bobs_collection_names(shared)
    assert listed == ["Jazz", "Records"]


async def _bobs_collection_names(shared: Shared) -> list[str]:
    found = (
        await shared.collection_repos.collections.list(
            scope=ContentFilter(user_id=BOB.id), page=PageRequest(limit=50)
        )
    ).items
    return sorted(c.name for c in found)


async def test_a_collection_that_cannot_travel_is_refused(shared: Shared) -> None:
    """A connection to one item would behave differently once imported."""
    _, _, tied, _ = await _alices_collections(shared)

    response = _client(shared).post(
        "/api/v1/bundles/export", json={"collection_ids": [str(tied)]}
    )

    assert response.status_code == 400
    assert "Tied to one" in response.json()["detail"]


async def test_a_collection_that_is_not_yours_is_not_found(shared: Shared) -> None:
    """Another person's collection cannot be exported."""
    manual, _, _, _ = await _alices_collections(shared)

    response = _client(shared, BOB).post(
        "/api/v1/bundles/export", json={"collection_ids": [str(manual)]}
    )

    assert response.status_code == 404


async def test_a_repeated_item_id_is_written_once(shared: Shared) -> None:
    """The same item asked for twice is exported once."""
    ids, _ = await _alices_records(shared)

    file = _export_items(shared, [ids[0], ids[0], ids[1]])

    assert [i["ref"] for i in file["items"]] == [str(ids[0]), str(ids[1])]


async def test_export_by_search_writes_every_item_the_search_finds(
    shared: Shared,
) -> None:
    """The query is the item search's own, and a bad one is a 400."""
    await _alices_records(shared)
    client = _client(shared)
    where = {"op": "and", "children": [{"kind": "text", "q": "Blue"}]}

    found = client.post(
        "/api/v1/bundles/export",
        json={"item_query": {"v": 1, "where": where, "sort": [{"by": "name"}]}},
    )
    bad = client.post("/api/v1/bundles/export", json={"item_query": {"v": 9}})

    assert found.status_code == 200, found.text
    assert [i["name"] for i in found.json()["items"]] == ["Blue"]
    assert bad.status_code == 400


def test_export_has_no_limit_on_how_many_items(shared: Shared) -> None:
    """More than a file used to hold is asked for; an unknown id is a 404, not a 422."""
    ids = [str(uuid.uuid7()) for _ in range(501)]

    response = _client(shared).post("/api/v1/bundles/export", json={"item_ids": ids})

    assert response.status_code == 404


async def test_a_taken_type_without_the_items_fields_stops_the_import(
    shared: Shared,
) -> None:
    """Items are not added under a type you have that lacks a field they use."""
    ids, _ = await _alices_records(shared)
    file = _export_items(shared, ids)
    await shared.targets(BOB).graph.create_item_type(
        BundleItemType(ref="record", slug="record", label="My records"), {}
    )

    bob = _client(shared, BOB)
    plan = bob.post("/api/v1/bundles/import/plan", json=file)
    refused = bob.post("/api/v1/bundles/import", json=file)

    assert plan.json()["ready"] is False
    assert plan.json()["blockers"][0]["code"] == "ItemTypeMismatchError"
    assert "'condition'" in plan.json()["blockers"][0]["reason"]
    assert refused.status_code >= 400


async def test_a_taken_type_with_the_fields_takes_the_items(shared: Shared) -> None:
    """The person's own type is used when it has every field the items fill in."""
    ids, _ = await _alices_records(shared)
    file = _export_items(shared, ids)
    await shared.targets(BOB).graph.create_item_type(
        BundleItemType(
            ref="record",
            slug="record",
            label="My records",
            attributes_schema={
                "type": "object",
                "properties": {"condition": {"type": "string"}},
            },
        ),
        {},
    )

    plan = _client(shared, BOB).post("/api/v1/bundles/import/plan", json=file)

    assert plan.json()["ready"] is True
    assert plan.json()["blockers"] == []


async def test_only_the_fields_items_use_decide_whether_a_type_fits(
    shared: Shared,
) -> None:
    """An item's own fields do not count, and an item with no values needs none."""
    file: dict[str, Any] = {
        "format": "menagerist-bundle",
        "version": 3,
        "presets": [],
        "relationship_types": [],
        "item_types": [{"ref": "record", "slug": "record", "label": "Record"}],
        "items": [
            {
                "ref": "one",
                "type_ref": "record",
                "name": "One",
                "attributes": {"mine": 1},
                "extra_schema": {
                    "type": "object",
                    "properties": {"mine": {"type": "integer"}},
                },
            },
            {"ref": "two", "type_ref": "record", "name": "Two"},
        ],
        "connections": [],
        "collections": [],
    }
    await shared.targets(BOB).graph.create_item_type(
        BundleItemType(ref="record", slug="record", label="Mine"), {}
    )

    plan = _client(shared, BOB).post("/api/v1/bundles/import/plan", json=file)

    assert plan.json()["ready"] is True


async def test_a_smart_collection_exports_as_a_snapshot_and_imports(
    shared: Shared,
) -> None:
    """The snapshot holds the matching items, with no conditions, and imports."""
    _, smart, tied, ids = await _alices_collections(shared)

    response = _client(shared).post(
        "/api/v1/bundles/export",
        json={"snapshot_collection_ids": [str(smart), str(tied)]},
    )

    assert response.status_code == 200
    file = response.json()
    assert [c["definition"] for c in file["collections"]] == [None, None]
    assert {i["ref"] for i in file["items"]} >= {str(i) for i in ids[:2]}
    bob = _client(shared, BOB)
    assert bob.post("/api/v1/bundles/import/plan", json=file).json()["ready"] is True


async def test_a_collection_cannot_go_both_ways(shared: Shared) -> None:
    """Asking for a collection as it is and as a snapshot is a 400."""
    _, smart, _, _ = await _alices_collections(shared)

    response = _client(shared).post(
        "/api/v1/bundles/export",
        json={"collection_ids": [str(smart)], "snapshot_collection_ids": [str(smart)]},
    )

    assert response.status_code == 400


async def test_the_export_options_say_how_each_collection_can_go(
    shared: Shared,
) -> None:
    """A manual collection has one way; a smart one two; a tied one only a snapshot."""
    manual, smart, tied, _ = await _alices_collections(shared)
    client = _client(shared)

    def options(collection: uuid.UUID) -> dict[str, Any]:
        response = client.get(
            f"/api/v1/bundles/export/collections/{collection}/options"
        )
        assert response.status_code == 200
        body: dict[str, Any] = response.json()
        return body

    assert options(manual) == {"smart": False, "definition_problem": None}
    assert options(smart) == {"smart": True, "definition_problem": None}
    problem = options(tied)
    assert problem["smart"] is True
    assert "cannot be in a bundle" in problem["definition_problem"]


async def test_the_export_options_of_another_persons_collection_are_not_found(
    shared: Shared,
) -> None:
    """Another person's collection is a 404."""
    manual, _, _, _ = await _alices_collections(shared)

    response = _client(shared, BOB).get(
        f"/api/v1/bundles/export/collections/{manual}/options"
    )

    assert response.status_code == 404
