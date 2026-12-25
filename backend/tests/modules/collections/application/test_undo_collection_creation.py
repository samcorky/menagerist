"""Taking back a collection an import made (#237)."""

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
from app.modules.collections.application.undo_collection_creation import (
    CreationUndone,
    UndoCollectionCreation,
    UndoCollectionCreationCommand,
)
from app.modules.collections.application.update_collection import (
    UpdateCollection,
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from tests.modules.collections.conftest import World

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
RUN, UNDO, ENTRY = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()


async def _imported(world: World) -> uuid.UUID:
    """A collection the import made and put an item on."""
    made = await CreateCollection(
        world.uow, GUARD, world.checker, world.connections
    ).handle(
        CreateCollectionCommand(name="Shelf", cause=CollectionCause.IMPORT, run_id=RUN),
        ME,
    )
    item = uuid.uuid7()
    world.items.add_owned(item, ME.id)
    await AddItemsToCollection(world.uow, GUARD, world.items).handle(
        AddItemsToCollectionCommand(
            collection_id=made.id,
            item_ids=[item],
            cause=CollectionCause.IMPORT,
            run_id=RUN,
        ),
        ME,
    )
    return made.id


async def _undo(world: World, collection_id: uuid.UUID) -> CreationUndone:
    return await UndoCollectionCreation(world.uow, GUARD).handle(
        UndoCollectionCreationCommand(
            collection_id=collection_id, made_by_run=RUN, run_id=UNDO, undoes=ENTRY
        ),
        ME,
    )


async def test_an_untouched_collection_is_deleted_as_an_undo(world: World) -> None:
    """Filling it was part of the import, and a second undo finds it gone."""
    collection = await _imported(world)
    assert await _undo(world, collection) is CreationUndone.REMOVED
    everyone = ContentFilter.everyone()
    assert await world.collections.get(collection, scope=everyone) is None
    change, _ = world.history.recorded[-1]
    assert change.action is CollectionAction.DELETED
    assert (change.cause, change.run_id, change.undoes) == (
        CollectionCause.UNDO,
        UNDO,
        ENTRY,
    )
    assert await _undo(world, collection) is CreationUndone.ALREADY_GONE


@pytest.mark.parametrize("known", [True, False])
async def test_a_collection_changed_since_is_kept(world: World, known: bool) -> None:
    """And so is one with no history to go by."""
    collection = await _imported(world)
    if known:
        await UpdateCollection(
            world.uow, GUARD, world.checker, world.connections
        ).handle(UpdateCollectionCommand(collection_id=collection, name="Mine"), ME)
    else:
        (await world.uow.__aenter__()).history = None
    assert await _undo(world, collection) is CreationUndone.CHANGED_SINCE
