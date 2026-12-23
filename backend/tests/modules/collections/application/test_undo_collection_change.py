"""Putting back what an entry of a collection's history changed."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.collections.application.add_items_to_collection import (
    AddItemsToCollection,
    AddItemsToCollectionCommand,
)
from app.modules.collections.application.create_collection import (
    CreateCollection,
    CreateCollectionCommand,
)
from app.modules.collections.application.remove_items_from_collection import (
    RemoveItemsFromCollection,
    RemoveItemsFromCollectionCommand,
)
from app.modules.collections.application.undo_collection_change import (
    UndoCollectionChange,
    UndoCollectionChangeCommand,
)
from app.modules.collections.application.update_collection import (
    UpdateCollection,
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
)
from app.modules.collections.domain.errors import (
    CollectionNotFoundError,
    HistoryEntryNotFoundError,
    InvalidDefinitionError,
    NotUndoableError,
)
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.undo import SkipReason
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from app.modules.collections.domain.collection import Collection
    from tests.modules.collections.conftest import World

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()


def _update(world: World) -> UpdateCollection:
    return UpdateCollection(world.uow, GUARD, world.checker, world.connections)


def _add(world: World) -> AddItemsToCollection:
    return AddItemsToCollection(world.uow, GUARD, world.items)


def _remove(world: World) -> RemoveItemsFromCollection:
    return RemoveItemsFromCollection(world.uow, GUARD)


def _undo(world: World) -> UndoCollectionChange:
    return UndoCollectionChange(
        world.uow, GUARD, _update(world), _add(world), _remove(world)
    )


async def _create(world: World) -> uuid.UUID:
    made = await CreateCollection(
        world.uow, GUARD, world.checker, world.connections
    ).handle(CreateCollectionCommand(name="Watchlist", description="Films"), ME)
    return made.id


def _entry_id(world: World, index: int) -> uuid.UUID:
    change, _ = world.history.recorded[index]
    return world.history._ids[id(change)]


async def _command(
    world: World, collection_id: uuid.UUID, index: int, fields: tuple[str, ...] | None
) -> UndoCollectionChangeCommand:
    return UndoCollectionChangeCommand(
        collection_id=collection_id, entry_id=_entry_id(world, index), fields=fields
    )


async def test_a_rename_is_put_back_as_a_new_change_that_names_it(world: World) -> None:
    """The name returns, and the undo is recorded with cause undo."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Weekend"), ME
    )

    outcome = await _undo(world).handle(
        await _command(world, collection_id, 1, None), ME
    )

    assert outcome.restored == ("name",)
    held = await world.collections.get(collection_id, scope=ContentFilter.of(ME.id))
    assert held is not None
    assert held.name == "Watchlist"
    last, _ = world.history.recorded[-1]
    assert (last.cause, last.undoes) == (CollectionCause.UNDO, _entry_id(world, 1))


async def test_a_field_changed_again_since_is_left_alone(world: World) -> None:
    """Only what still stands is put back; the rest is reported."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(
            collection_id=collection_id, name="Weekend", description="Shorts"
        ),
        ME,
    )
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Again"), ME
    )

    outcome = await _undo(world).handle(
        await _command(world, collection_id, 1, None), ME
    )

    assert outcome.restored == ("description",)
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("name", SkipReason.CHANGED_SINCE)
    ]


async def test_a_description_that_was_empty_is_cleared(world: World) -> None:
    """An old value of nothing puts the description back to nothing."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, description=""), ME
    )
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, description="Again"), ME
    )

    outcome = await _undo(world).handle(
        await _command(world, collection_id, 2, ("description",)), ME
    )

    assert outcome.restored == ("description",)
    held = await world.collections.get(collection_id, scope=ContentFilter.of(ME.id))
    assert held is not None
    assert not held.description


async def test_a_change_to_the_slug_cannot_be_put_back(world: World) -> None:
    """The slug is not among what can be set again."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, slug="shelf"), ME
    )

    outcome = await _undo(world).handle(
        await _command(world, collection_id, 1, None), ME
    )

    assert outcome.restored == ()
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("slug", SkipReason.NOT_UNDOABLE)
    ]


async def test_a_refused_restore_is_reported_not_raised(world: World) -> None:
    """If putting a field back breaks a rule, it is listed as not allowed."""
    collection_id = await _create(world)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=collection_id, name="Weekend"), ME
    )

    class _Refuses(UpdateCollection):
        async def _handle(
            self, command: UpdateCollectionCommand, actor: Actor
        ) -> Collection:
            raise InvalidDefinitionError("no")

    undo = UndoCollectionChange(
        world.uow,
        GUARD,
        _Refuses(world.uow, GUARD, world.checker, world.connections),
        _add(world),
        _remove(world),
    )
    outcome = await undo.handle(await _command(world, collection_id, 1, None), ME)

    assert outcome.restored == ()
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("name", SkipReason.NOT_ALLOWED)
    ]


async def test_items_added_are_taken_off_and_items_removed_put_back(
    world: World,
) -> None:
    """Membership undoes both ways, by the ids the entry kept."""
    collection_id = await _create(world)
    first, second = uuid.uuid4(), uuid.uuid4()
    for item in (first, second):
        world.items.add_owned(item, ME.id)
    await _add(world).handle(
        AddItemsToCollectionCommand(
            collection_id=collection_id, item_ids=[first, second]
        ),
        ME,
    )
    scope = ContentFilter.of(ME.id)

    taken = await _undo(world).handle(await _command(world, collection_id, 1, None), ME)
    assert taken.restored == ("item_ids",)
    assert await world.memberships.item_ids(collection_id, scope=scope) == set()

    await _add(world).handle(
        AddItemsToCollectionCommand(collection_id=collection_id, item_ids=[first]), ME
    )
    await _remove(world).handle(
        RemoveItemsFromCollectionCommand(collection_id=collection_id, item_ids=[first]),
        ME,
    )
    last_removed = len(world.history.recorded) - 1
    back = await _undo(world).handle(
        await _command(world, collection_id, last_removed, None), ME
    )
    assert back.restored == ("item_ids",)
    assert await world.memberships.item_ids(collection_id, scope=scope) == {first}


async def test_naming_other_fields_leaves_membership_alone(world: World) -> None:
    """Asking for a field the entry did not change does nothing."""
    collection_id = await _create(world)
    item = uuid.uuid4()
    world.items.add_owned(item, ME.id)
    await _add(world).handle(
        AddItemsToCollectionCommand(collection_id=collection_id, item_ids=[item]), ME
    )

    outcome = await _undo(world).handle(
        await _command(world, collection_id, 1, ("name",)), ME
    )

    assert outcome.restored == ()
    assert await world.memberships.item_ids(
        collection_id, scope=ContentFilter.of(ME.id)
    ) == {item}


async def test_a_change_too_big_to_be_kept_whole_is_not_undoable(world: World) -> None:
    """Only a capped list of ids was kept, so it cannot be reversed."""
    collection_id = await _create(world)
    collection = await world.collections.get(
        collection_id, scope=ContentFilter.of(ME.id)
    )
    assert collection is not None
    world.history.recorded.append(
        (
            world.history.recorded[0][0].__class__(
                action=CollectionAction.ITEMS_ADDED,
                collection_id=collection_id,
                owner_id=ME.id,
                changes={
                    "count": {"new": 500},
                    "item_ids": {"new": [str(uuid.uuid4())]},
                },
                at=collection.updated_at,
            ),
            ME,
        )
    )
    world.history._ids[id(world.history.recorded[-1][0])] = uuid.uuid7()

    with pytest.raises(NotUndoableError):
        await _undo(world).handle(
            await _command(world, collection_id, len(world.history.recorded) - 1, None),
            ME,
        )


async def test_only_a_change_of_details_or_items_can_be_undone(world: World) -> None:
    """A creation has nothing to put back here."""
    collection_id = await _create(world)

    with pytest.raises(NotUndoableError):
        await _undo(world).handle(await _command(world, collection_id, 0, None), ME)


async def test_an_unknown_entry_or_collection_is_not_found(world: World) -> None:
    """Both are refused before anything is read."""
    collection_id = await _create(world)

    with pytest.raises(HistoryEntryNotFoundError):
        await _undo(world).handle(
            UndoCollectionChangeCommand(
                collection_id=collection_id, entry_id=uuid.uuid7()
            ),
            ME,
        )
    with pytest.raises(CollectionNotFoundError):
        await _undo(world).handle(
            UndoCollectionChangeCommand(
                collection_id=uuid.uuid7(), entry_id=_entry_id(world, 0)
            ),
            ME,
        )


async def test_without_a_recorder_the_entry_is_not_found(world: World) -> None:
    """Where no history is kept there is nothing to undo."""
    collection_id = await _create(world)
    bare = CollectionsRepos(
        collections=world.collections, memberships=world.memberships
    )
    undo = UndoCollectionChange(
        InMemoryUnitOfWork(bare), GUARD, _update(world), _add(world), _remove(world)
    )

    with pytest.raises(HistoryEntryNotFoundError):
        await undo.handle(
            UndoCollectionChangeCommand(
                collection_id=collection_id, entry_id=uuid.uuid7()
            ),
            ME,
        )


async def test_a_smart_collections_conditions_are_put_back(world: World) -> None:
    """The old definition returns."""
    old = {"v": 1, "where": {"kind": "type", "in": ["film"]}}
    new = {"v": 1, "where": {"kind": "type", "in": ["book"]}}
    made = await CreateCollection(
        world.uow, GUARD, world.checker, world.connections
    ).handle(CreateCollectionCommand(name="Smart", definition=old), ME)
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=made.id, definition=new), ME
    )

    outcome = await _undo(world).handle(await _command(world, made.id, 1, None), ME)

    assert outcome.restored == ("definition",)
    held = await world.collections.get(made.id, scope=ContentFilter.of(ME.id))
    assert held is not None
    assert held.definition == old
