"""Favouriting a collection: each person's own flag, and the list filter."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

from app.modules.collections.application.create_collection import (
    CreateCollection,
    CreateCollectionCommand,
)
from app.modules.collections.application.get_collection import (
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
from app.modules.collections.domain.collection import Membership
from app.modules.collections.domain.errors import CollectionNotFoundError
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from tests.modules.collections.conftest import World

ALICE = Actor(id=uuid.UUID(int=101), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=102), roles=frozenset({"member"}))
POLICY = InMemoryAccessGuard()


def _repos(world: World) -> CollectionsRepos:
    return CollectionsRepos(
        collections=world.collections, memberships=world.memberships
    )


async def _create(world: World, actor: Actor, name: str = "Jazz") -> uuid.UUID:
    created = await CreateCollection(
        world.uow, POLICY, world.checker, world.connections
    ).handle(CreateCollectionCommand(name=name), actor)
    return created.id


def _update(world: World) -> UpdateCollection:
    return UpdateCollection(world.uow, POLICY, world.checker, world.connections)


async def _favourite(world: World, actor: Actor, shelf: uuid.UUID, on: bool) -> None:
    await _update(world).handle(
        UpdateCollectionCommand(collection_id=shelf, favourite=on), actor
    )


async def test_favouriting_alone_leaves_the_collection_untouched(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the flag is stored: no save, no new updated_at, and it is committed."""
    shelf = await _create(world, ALICE)
    stored = await world.collections.get(shelf, scope=ContentFilter.of(ALICE.id))
    assert stored is not None
    stored.updated_at = datetime(2000, 1, 1, tzinfo=UTC)
    save = AsyncMock(wraps=world.collections.save)
    monkeypatch.setattr(world.collections, "save", save)
    world.uow.committed = False

    result = await _update(world).handle(
        UpdateCollectionCommand(collection_id=shelf, favourite=True), ALICE
    )

    save.assert_not_awaited()
    assert result.favourite is True
    assert result.updated_at == datetime(2000, 1, 1, tzinfo=UTC)
    assert world.uow.committed is True


async def test_a_favourite_shows_on_get_and_goes_when_taken_off(world: World) -> None:
    """Get reports the viewer's flag, and unfavouriting clears it."""
    shelf = await _create(world, ALICE)
    get = GetCollection(
        _repos(world), POLICY, world.items, world.checker, world.connections
    )

    await _favourite(world, ALICE, shelf, True)
    on = (await get.handle(GetCollectionQuery(collection_id=shelf), ALICE)).collection
    seen_on = on.favourite
    await _favourite(world, ALICE, shelf, False)
    off = (await get.handle(GetCollectionQuery(collection_id=shelf), ALICE)).collection

    assert seen_on is True
    assert off.favourite is False


async def test_a_favourite_can_be_set_with_other_changes(world: World) -> None:
    """A rename and a favourite in one request both apply."""
    shelf = await _create(world, ALICE, "Old")

    result = await _update(world).handle(
        UpdateCollectionCommand(collection_id=shelf, name="New", favourite=True),
        ALICE,
    )

    assert (result.name, result.favourite) == ("New", True)


async def test_someone_else_cannot_favourite_the_collection(world: World) -> None:
    """Another person sees no such collection, and nothing is recorded."""
    shelf = await _create(world, ALICE)

    with pytest.raises(CollectionNotFoundError):
        await _favourite(world, BOB, shelf, True)

    mine = await world.collections.get(shelf, scope=ContentFilter.of(ALICE.id))
    assert mine is not None
    assert mine.favourite is False


async def test_list_keeps_favourites_or_the_rest(world: World) -> None:
    """The favourite filter keeps the caller's favourites, or only the others."""
    liked = await _create(world, ALICE, "Liked")
    await _create(world, ALICE, "Plain")
    await _favourite(world, ALICE, liked, True)
    handler = ListCollections(_repos(world), POLICY, world.items, world.connections)

    async def names(favourite: bool | None) -> list[str]:
        result = await handler.handle(ListCollectionsQuery(favourite=favourite), ALICE)
        return sorted(s.collection.name for s in result.items)

    assert await names(True) == ["Liked"]
    assert await names(False) == ["Plain"]
    assert await names(None) == ["Liked", "Plain"]


async def test_list_by_item_keeps_only_favourites_among_those_holding_it(
    world: World,
) -> None:
    """The favourite filter also applies when the list is for one item."""
    liked = await _create(world, ALICE, "Liked")
    plain = await _create(world, ALICE, "Plain")
    other = await _create(world, ALICE, "Other")
    item = uuid.uuid7()
    world.items.live = {item}
    for shelf in (liked, plain):
        await world.memberships.add(
            Membership(collection_id=shelf, item_id=item, added_at=datetime.now(UTC))
        )
    await _favourite(world, ALICE, liked, True)
    await _favourite(world, ALICE, other, True)
    handler = ListCollections(_repos(world), POLICY, world.items, world.connections)

    result = await handler.handle(
        ListCollectionsQuery(item_id=item, favourite=True), ALICE
    )

    assert [s.collection.name for s in result.items] == ["Liked"]
