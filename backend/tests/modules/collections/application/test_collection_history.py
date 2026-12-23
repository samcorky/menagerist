"""A collection's changes are recorded in its history, with the change."""

import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.collections.application.add_items_to_collection import (
    AddItemsToCollection,
    AddItemsToCollectionCommand,
)
from app.modules.collections.application.create_collection import (
    CreateCollection,
    CreateCollectionCommand,
)
from app.modules.collections.application.delete_collection import (
    DeleteCollection,
    DeleteCollectionCommand,
)
from app.modules.collections.application.list_collection_history import (
    ListCollectionHistory,
    ListCollectionHistoryQuery,
)
from app.modules.collections.application.purge_collection import (
    PurgeCollection,
    PurgeCollectionCommand,
)
from app.modules.collections.application.purge_deleted_collection import (
    PurgeDeletedCollection,
    PurgeDeletedCollectionCommand,
)
from app.modules.collections.application.purge_expired_collections import (
    PurgeExpiredCollections,
    PurgeExpiredCollectionsCommand,
)
from app.modules.collections.application.remove_item_from_collection import (
    RemoveItemFromCollection,
    RemoveItemFromCollectionCommand,
)
from app.modules.collections.application.remove_items_from_collection import (
    RemoveItemsFromCollection,
    RemoveItemsFromCollectionCommand,
)
from app.modules.collections.application.restore_collection import (
    RestoreCollection,
    RestoreCollectionCommand,
)
from app.modules.collections.application.update_collection import (
    UpdateCollection,
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection_history import (
    MAX_ITEM_IDS_KEPT,
    CollectionAction,
    membership_changes,
)
from app.modules.collections.domain.errors import CollectionNotFoundError
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from datetime import datetime

    from tests.modules.collections.conftest import World

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
YOU = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()


def _actions(world: World) -> list[CollectionAction]:
    return [change.action for change, _ in world.history.recorded]


async def _create(
    world: World, *, definition: dict[str, Any] | None = None
) -> uuid.UUID:
    made = await CreateCollection(
        world.uow, GUARD, world.checker, world.connections
    ).handle(CreateCollectionCommand(name="Watchlist", definition=definition), ME)
    return made.id


def _update(world: World) -> UpdateCollection:
    return UpdateCollection(world.uow, GUARD, world.checker, world.connections)


async def test_a_new_collection_is_recorded_with_what_it_holds(world: World) -> None:
    """Everything kept about it is new."""
    await _create(world)

    ((change, actor),) = world.history.recorded
    assert change.action is CollectionAction.CREATED
    assert actor == ME
    assert change.changes["name"] == {"new": "Watchlist"}
    assert change.owner_id == ME.id


async def test_an_edit_records_only_what_changed(world: World) -> None:
    """The name's old and new; an edit that changes nothing records nothing."""
    collection_id = await _create(world)

    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Weekend"), ME
    )
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Weekend"), ME
    )

    assert _actions(world) == [CollectionAction.CREATED, CollectionAction.UPDATED]
    assert world.history.recorded[1][0].changes == {
        "name": {"old": "Watchlist", "new": "Weekend"}
    }


async def test_a_smart_collections_condition_change_is_recorded(world: World) -> None:
    """Old and new definition."""
    old = {"v": 1, "where": {"kind": "type", "in": ["film"]}}
    new = {"v": 1, "where": {"kind": "type", "in": ["game"]}}
    collection_id = await _create(world, definition=old)

    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, definition=new), ME
    )

    assert world.history.recorded[1][0].changes == {
        "definition": {"old": old, "new": new}
    }


async def test_only_the_favourite_changing_records_nothing(world: World) -> None:
    """A favourite is the viewer's own, not the collection's."""
    collection_id = await _create(world)

    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, favourite=True), ME
    )

    assert _actions(world) == [CollectionAction.CREATED]


async def test_deleting_and_restoring_are_recorded(world: World) -> None:
    """Each is an entry of its own."""
    collection_id = await _create(world)

    await DeleteCollection(world.uow, GUARD).handle(
        DeleteCollectionCommand(collection_id=collection_id), ME
    )
    await RestoreCollection(world.uow, GUARD).handle(
        RestoreCollectionCommand(collection_id=collection_id), ME
    )

    assert _actions(world) == [
        CollectionAction.CREATED,
        CollectionAction.DELETED,
        CollectionAction.RESTORED,
    ]


async def test_items_joining_and_leaving_are_recorded_with_their_ids(
    world: World,
) -> None:
    """One entry for each request that changed something."""
    collection_id = await _create(world)
    first, second, third = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for item in (first, second, third):
        world.items.add_owned(item, ME.id)

    await AddItemsToCollection(world.uow, GUARD, world.items).handle(
        AddItemsToCollectionCommand(
            collection_id=collection_id, item_ids=[first, second, third]
        ),
        ME,
    )
    await AddItemsToCollection(world.uow, GUARD, world.items).handle(
        AddItemsToCollectionCommand(collection_id=collection_id, item_ids=[first]), ME
    )
    await RemoveItemFromCollection(world.uow, GUARD).handle(
        RemoveItemFromCollectionCommand(collection_id=collection_id, item_id=first), ME
    )
    await RemoveItemFromCollection(world.uow, GUARD).handle(
        RemoveItemFromCollectionCommand(collection_id=collection_id, item_id=first), ME
    )
    await RemoveItemsFromCollection(world.uow, GUARD).handle(
        RemoveItemsFromCollectionCommand(
            collection_id=collection_id, item_ids=[second, uuid.uuid4()]
        ),
        ME,
    )

    assert _actions(world) == [
        CollectionAction.CREATED,
        CollectionAction.ITEMS_ADDED,
        CollectionAction.ITEMS_REMOVED,
        CollectionAction.ITEMS_REMOVED,
    ]
    added = world.history.recorded[1][0].changes
    assert added["count"] == {"new": 3}
    assert added["item_ids"] == {"new": [str(first), str(second), str(third)]}
    assert world.history.recorded[3][0].changes["count"] == {"old": 1}


def test_a_big_change_keeps_a_count_and_only_the_first_ids() -> None:
    """The ids are capped; the count is not."""
    ids = [uuid.uuid4() for _ in range(MAX_ITEM_IDS_KEPT + 5)]

    changes = membership_changes(ids, added=True)

    assert changes["count"] == {"new": len(ids)}
    assert len(changes["item_ids"]["new"]) == MAX_ITEM_IDS_KEPT


async def test_history_reads_newest_first_for_the_owner_only(world: World) -> None:
    """Another person's scope finds no collection."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Weekend"), ME
    )
    lister = ListCollectionHistory(
        CollectionsRepos(
            collections=world.collections,
            memberships=world.memberships,
            history=world.history,
        ),
        GUARD,
    )

    page = await lister.handle(
        ListCollectionHistoryQuery(collection_id=collection_id), ME
    )
    assert [e.action for e in page.items] == [
        CollectionAction.UPDATED,
        CollectionAction.CREATED,
    ]
    with pytest.raises(CollectionNotFoundError):
        await lister.handle(
            ListCollectionHistoryQuery(collection_id=collection_id), YOU
        )


async def test_history_is_empty_where_none_is_kept(world: World) -> None:
    """A world without a graph has no history to read."""
    collection_id = await _create(world)
    lister = ListCollectionHistory(
        CollectionsRepos(collections=world.collections, memberships=world.memberships),
        GUARD,
    )

    page = await lister.handle(
        ListCollectionHistoryQuery(collection_id=collection_id), ME
    )

    assert page.items == []


async def test_purging_a_collection_forgets_its_history(world: World) -> None:
    """Every way of purging clears the entries too."""
    first, second, third = [await _create(world) for _ in range(3)]
    for gone in (second, third):
        await DeleteCollection(world.uow, GUARD).handle(
            DeleteCollectionCommand(collection_id=gone), ME
        )

    await PurgeCollection(world.uow, GUARD).handle(
        PurgeCollectionCommand(collection_id=first), ME
    )
    await PurgeDeletedCollection(world.uow, GUARD).handle(
        PurgeDeletedCollectionCommand(collection_id=second), ME
    )
    cutoff: datetime = world.collections._collections[third].deleted_at  # type: ignore[assignment]
    await PurgeExpiredCollections(world.uow, GUARD).handle(
        PurgeExpiredCollectionsCommand(older_than=cutoff + timedelta(seconds=1)), ME
    )

    assert world.history.recorded == []
