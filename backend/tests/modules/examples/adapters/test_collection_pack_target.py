"""The real collection target and the graph target's collection rules, in memory."""

import dataclasses
import uuid
from typing import TYPE_CHECKING

import pytest

from app.entrypoints.api.shared.bridges import transfer_targets
from app.entrypoints.api.shared.bridges.collection_connections import (
    GraphConnectionLookup,
)
from app.entrypoints.api.shared.bridges.collection_definitions import (
    GraphDefinitionChecker,
)
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    build_in_memory_collections_repos,
    in_memory_collection_stores,
    in_memory_graph_stores,
)
from app.modules.collections.domain.collection import Collection, CollectionKind
from app.modules.collections.domain.errors import (
    CollectionKindError,
    InvalidDefinitionError,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.transfer.domain.bundle import BundleCollection
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.ports.targets import RemoveResult
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.paging import PageRequest
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from tests.modules.examples.conftest import MakeWorld, SamplePack, World


class Rig:
    """A real collection target and graph target over shared in-memory storage."""

    def __init__(
        self,
        *,
        world: World,
        repos: CollectionsRepos,
        target: CollectionPackTarget,
        graph: GraphPackTarget,
        blue: uuid.UUID,
        ada: uuid.UUID,
    ) -> None:
        self.world = world
        self.repos = repos
        self.target = target
        self.graph = graph
        self.blue = blue
        self.ada = ada


_SPEC = BundleCollection(ref="c", name="Both", description="Two", item_refs=("a", "b"))


async def _rig(make_world: MakeWorld, sample_pack: SamplePack) -> Rig:
    world = make_world()
    repos = build_in_memory_collections_repos()
    pack = sample_pack()
    presets = {o.ref: o.entity_id for o in await world.presets.ensure(pack.presets)}
    for item_type in pack.item_types:
        await world.graph.create_item_type(item_type, presets)
    blue = await world.graph.create_item(pack.items[0], type_slug="demo-record")
    ada = await world.graph.create_item(pack.items[1], type_slug="demo-person")
    return Rig(
        world=world,
        repos=repos,
        target=CollectionPackTarget(
            in_memory_collection_stores(repos, world.graph_repos), world.actor
        ),
        graph=GraphPackTarget(
            in_memory_graph_stores(
                world.graph_repos, world.media_repos, world.preset_repos, repos
            ),
            world.actor,
        ),
        blue=blue.entity_id,
        ada=ada.entity_id,
    )


async def test_create_returns_the_stored_content(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Content has the stored name, description and sorted member ids."""
    rig = await _rig(make_world, sample_pack)

    created = await rig.target.create_collection(_SPEC, item_ids=[rig.blue, rig.ada])

    assert created.content == {
        "name": "Both",
        "description": "Two",
        "members": sorted([str(rig.blue), str(rig.ada)]),
    }
    inspection = await rig.target.inspect(created.entity_id)
    assert inspection is not None
    assert inspection.content == created.content
    assert (inspection.has_user_data, inspection.still_in_use) == (False, False)


async def test_slugs_are_derived_and_never_clash(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """A second collection with the same name gets a suffixed slug."""
    rig = await _rig(make_world, sample_pack)

    first = await rig.target.create_collection(_SPEC, item_ids=[rig.blue])
    second = await rig.target.create_collection(_SPEC, item_ids=[rig.blue])

    slugs = []
    for created in (first, second):
        stored = await rig.repos.collections.get(
            created.entity_id, scope=ContentFilter.everyone()
        )
        assert stored is not None
        slugs.append(stored.slug.value)
    assert slugs == ["both", "both-2"]


async def test_a_deleted_member_changes_the_content(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Members count only live items, so a deleted item reads as an edit."""
    rig = await _rig(make_world, sample_pack)
    created = await rig.target.create_collection(_SPEC, item_ids=[rig.blue, rig.ada])

    await rig.graph.remove(EntityKind.ITEM, rig.ada)
    inspection = await rig.target.inspect(created.entity_id)

    assert inspection is not None
    assert inspection.content != created.content
    assert inspection.content["members"] == [str(rig.blue)]


async def test_remove_then_inspect_and_remove_again(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """A removed collection inspects as gone and removes as already gone."""
    rig = await _rig(make_world, sample_pack)
    created = await rig.target.create_collection(_SPEC, item_ids=[rig.blue])

    assert await rig.target.remove(created.entity_id) is RemoveResult.REMOVED
    assert await rig.target.inspect(created.entity_id) is None
    assert await rig.target.remove(created.entity_id) is RemoveResult.ALREADY_GONE
    assert await rig.target.inspect(uuid.uuid7()) is None


async def test_a_failed_item_add_leaves_no_collection_behind(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """An unknown item id aborts the create and removes the empty collection."""
    rig = await _rig(make_world, sample_pack)

    with pytest.raises(ValidationError):
        await rig.target.create_collection(_SPEC, item_ids=[rig.blue, uuid.uuid7()])

    assert (
        await rig.repos.collections.list(
            scope=ContentFilter.everyone(), page=PageRequest(limit=10)
        )
    ).items == []


async def test_an_item_on_a_live_collection_is_user_data(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Membership of any live collection marks the item; deleting it clears that."""
    rig = await _rig(make_world, sample_pack)
    before = await rig.graph.inspect(EntityKind.ITEM, rig.ada)
    assert before is not None
    assert before.has_user_data is False

    created = await rig.target.create_collection(_SPEC, item_ids=[rig.ada])
    held = await rig.graph.inspect(EntityKind.ITEM, rig.ada)
    assert held is not None
    assert held.has_user_data is True

    await rig.target.remove(created.entity_id)
    released = await rig.graph.inspect(EntityKind.ITEM, rig.ada)
    assert released is not None
    assert released.has_user_data is False


@pytest.mark.parametrize("kind", [EntityKind.PRESET, EntityKind.COLLECTION])
async def test_the_graph_target_rejects_kinds_it_does_not_handle(
    make_world: MakeWorld, sample_pack: SamplePack, kind: EntityKind
) -> None:
    """Inspecting or removing a kind owned by another target fails loudly."""
    rig = await _rig(make_world, sample_pack)

    with pytest.raises(ValueError, match="does not handle"):
        await rig.graph.inspect(kind, uuid.uuid7())
    with pytest.raises(ValueError, match="does not handle"):
        await rig.graph.remove(kind, uuid.uuid7())


_SMART = BundleCollection(
    ref="s",
    name="Records",
    definition={
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "type", "in": ["demo-record"]}]},
    },
)


async def test_a_smart_collection_is_stored_with_its_definition(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """The stored collection is dynamic, has no members and shows the definition."""
    rig = await _rig(make_world, sample_pack)

    created = await rig.target.create_collection(_SMART, item_ids=[])

    stored = await rig.repos.collections.get(
        created.entity_id, scope=ContentFilter.everyone()
    )
    assert stored is not None
    assert stored.kind is CollectionKind.DYNAMIC
    assert stored.definition == _SMART.definition
    assert created.content == {
        "name": "Records",
        "description": None,
        "members": [],
        "definition": _SMART.definition,
    }
    inspection = await rig.target.inspect(created.entity_id)
    assert inspection is not None
    assert inspection.content == created.content


async def test_a_definition_the_collections_check_refuses_creates_nothing(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """The install path validates as `POST /collection` does."""
    rig = await _rig(make_world, sample_pack)
    bad = BundleCollection(
        ref="s", name="Bad", definition={"v": 1, "where": {"op": "x"}}
    )

    with pytest.raises(InvalidDefinitionError):
        await rig.target.create_collection(bad, item_ids=[])

    assert (
        await rig.repos.collections.list(
            scope=ContentFilter.everyone(), page=PageRequest(limit=10)
        )
    ).items == []


async def test_the_install_checker_is_the_one_the_collection_routes_use() -> None:
    """The placeholder that refused every definition is gone; the real one is used."""
    assert not hasattr(transfer_targets, "RejectingDefinitionChecker")
    repos = build_in_memory_graph_repos()
    stores = in_memory_collection_stores(build_in_memory_collections_repos(), repos)
    async with stores.checker() as checker:
        assert type(checker) is GraphDefinitionChecker


async def test_chosen_totals_are_stored_read_back_and_inspected(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """A collection's totals are created with it, exported, and part of its content."""
    rig = await _rig(make_world, sample_pack)
    totals = (
        {"fn": "sum", "type": "demo-record", "key": "price"},
        {"fn": "count"},
    )
    spec = dataclasses.replace(_SPEC, summary=totals)

    created = await rig.target.create_collection(spec, item_ids=[rig.blue])
    read = await rig.target.read_collections([created.entity_id])

    assert created.content["summary"] == list(totals)
    assert read[0].summary == totals
    plain = await rig.target.create_collection(_SPEC, item_ids=[rig.blue])
    assert "summary" not in plain.content
    assert (await rig.target.read_collections([plain.entity_id]))[0].summary is None


async def test_a_collection_of_connections_cannot_go_in_a_bundle_yet(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """A bundle names item searches only; a connection search is refused."""
    rig = await _rig(make_world, sample_pack)
    shelf = Collection.create(
        name="Stars",
        slug=Slug("stars"),
        owner_id=rig.world.actor.id,
        definition={"v": 1, "where": None},
        connections=True,
    )
    await rig.repos.collections.add(shelf)

    with pytest.raises(CollectionKindError):
        await rig.target.read_collections([shelf.id])
    async with in_memory_collection_stores(
        rig.repos, rig.world.graph_repos
    ).connections() as lookup:
        assert type(lookup) is GraphConnectionLookup
