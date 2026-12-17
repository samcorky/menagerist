"""Collections of connections: a search over connections kept under a name."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.collections.application.count_collection_items import (
    CountCollectionItems,
    CountCollectionItemsQuery,
)
from app.modules.collections.application.create_collection import (
    CreateCollection,
    CreateCollectionCommand,
)
from app.modules.collections.application.get_collection import (
    ITEM_COUNT_CAP,
    GetCollection,
    GetCollectionQuery,
)
from app.modules.collections.application.list_collections import (
    ListCollections,
    ListCollectionsQuery,
)
from app.modules.collections.application.update_collection import (
    UpdateCollection,
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection import Collection, CollectionKind
from app.modules.collections.domain.errors import (
    CollectionKindError,
    InvalidCollectionError,
    InvalidDefinitionError,
)
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from tests.modules.collections.conftest import World

ACTOR = Actor(id=uuid.uuid7())
SEARCH: dict[str, Any] = {"v": 1, "where": None}


def _repos(world: World) -> CollectionsRepos:
    return CollectionsRepos(
        collections=world.collections, memberships=world.memberships
    )


def _create(world: World) -> CreateCollection:
    return CreateCollection(
        world.uow, InMemoryAccessGuard(), world.checker, world.connections
    )


async def _stored(world: World, definition: dict[str, Any] = SEARCH) -> Collection:
    shelf = Collection.create(
        name="Stars",
        slug=Slug("stars"),
        owner_id=ACTOR.id,
        definition=definition,
        connections=True,
    )
    await world.collections.add(shelf)
    return shelf


def test_a_collection_of_connections_needs_a_search() -> None:
    """With no definition there is nothing to list."""
    with pytest.raises(InvalidCollectionError):
        Collection.create(
            name="Stars", slug=Slug("stars"), owner_id=ACTOR.id, connections=True
        )


def test_a_collection_of_connections_holds_no_items() -> None:
    """Membership cannot be edited on it, and its search can."""
    shelf = Collection.create(
        name="Stars",
        slug=Slug("stars"),
        owner_id=ACTOR.id,
        definition=SEARCH,
        connections=True,
    )

    assert shelf.kind is CollectionKind.CONNECTIONS
    shelf.ensure_dynamic()
    with pytest.raises(CollectionKindError):
        shelf.ensure_manual_membership()


async def test_create_checks_the_search_as_connections(world: World) -> None:
    """The connection checker judges it, not the item one."""
    world.connections.broken.add("bad")
    not_an_item_search: dict[str, Any] = {"v": 1, "where": "nope"}

    made = await _create(world).handle(
        CreateCollectionCommand(
            name="Stars", definition=not_an_item_search, connections=True
        ),
        ACTOR,
    )
    assert made.kind is CollectionKind.CONNECTIONS
    with pytest.raises(InvalidDefinitionError):
        await _create(world).handle(
            CreateCollectionCommand(
                name="Bad",
                definition={**SEARCH, "marker": "bad"},
                connections=True,
            ),
            ACTOR,
        )


async def test_update_checks_a_new_search_as_connections(world: World) -> None:
    """A replacement search goes to the connection checker too."""
    shelf = await _stored(world)
    update = UpdateCollection(
        world.uow, InMemoryAccessGuard(), world.checker, world.connections
    )

    changed = await update.handle(
        UpdateCollectionCommand(
            collection_id=shelf.id, definition={"v": 1, "where": "nope"}
        ),
        ACTOR,
    )
    assert changed.definition == {"v": 1, "where": "nope"}
    world.connections.broken.add("bad")
    with pytest.raises(InvalidDefinitionError):
        await update.handle(
            UpdateCollectionCommand(
                collection_id=shelf.id, definition={**SEARCH, "marker": "bad"}
            ),
            ACTOR,
        )


async def test_get_counts_connections_with_a_cap_and_warns(world: World) -> None:
    """The count is of connections, capped like a smart collection's."""
    shelf = await _stored(world, {**SEARCH, "marker": "old"})
    world.connections.count = ITEM_COUNT_CAP + 5
    world.connections.stale["old"] = "Connection type gone"
    world.items.live = {uuid.uuid7()}

    summary = await GetCollection(
        _repos(world),
        InMemoryAccessGuard(),
        world.items,
        world.checker,
        world.connections,
    ).handle(GetCollectionQuery(collection_id=shelf.id), ACTOR)

    assert (summary.item_count, summary.item_count_capped) == (ITEM_COUNT_CAP, True)
    assert [w.message for w in summary.warnings] == ["Connection type gone"]


async def test_get_reports_a_search_that_no_longer_reads_as_a_warning(
    world: World,
) -> None:
    """A search the checker now refuses matches nothing and says why."""
    shelf = await _stored(world, {**SEARCH, "marker": "bad"})
    world.connections.broken.add("bad")

    summary = await GetCollection(
        _repos(world),
        InMemoryAccessGuard(),
        world.items,
        world.checker,
        world.connections,
    ).handle(GetCollectionQuery(collection_id=shelf.id), ACTOR)

    assert [w.message for w in summary.warnings] == [
        "where: Not something a connection has."
    ]


async def test_count_is_exact(world: World) -> None:
    """The exact count has no cap."""
    shelf = await _stored(world)
    world.connections.count = ITEM_COUNT_CAP + 5

    counted = await CountCollectionItems(
        _repos(world), InMemoryAccessGuard(), world.items, world.connections
    ).handle(CountCollectionItemsQuery(collection_id=shelf.id), ACTOR)

    assert counted == ITEM_COUNT_CAP + 5


async def test_it_is_not_in_the_collections_an_item_is_in(world: World) -> None:
    """Filtering by an item leaves a collection of connections out."""
    await _stored(world)
    item = uuid.uuid7()
    world.items.live = {item}

    listed = await ListCollections(
        _repos(world), InMemoryAccessGuard(), world.items, world.connections
    ).handle(ListCollectionsQuery(item_id=item), ACTOR)

    assert listed.items == []
