"""Every lock in force, by kind, and one rule for when an account is locked."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import time_machine

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.identity.application.list_users import ListUsers, ListUsersQuery
from app.modules.identity.application.sign_in_locks import (
    GetSignInLocks,
    GetSignInLocksQuery,
    LockGroup,
    SignInLocks,
)
from app.modules.identity.application.sign_in_throttle import (
    device_key,
    ip_key,
    token_ip_key,
    user_id_key,
    username_key,
)
from app.modules.identity.domain.throttle import AttemptWindow, ThrottleKey
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from tests.modules.identity.conftest import MakeUser, World

NOW = datetime(2026, 12, 30, 14, tzinfo=UTC)
MEMBER = Actor(id=uuid.uuid7(), roles=frozenset({"member"}))
NOTHING = SignInLocks(
    accounts=LockGroup(),
    unknown_names=LockGroup(),
    addresses=LockGroup(),
    browsers=LockGroup(),
)


def _repos(world: World) -> IdentityRepos:
    return IdentityRepos(
        users=world.users,
        sessions=world.sessions,
        attempts=world.attempts,
        tokens=world.tokens,
        devices=world.devices,
    )


def _lock(world: World, key: ThrottleKey, minutes: int | None) -> None:
    """A counter for `key`, locked for `minutes` from NOW, or counting but open."""
    world.attempts.windows[key] = AttemptWindow(
        count=5,
        window_start=NOW - timedelta(minutes=5),
        locked_until=None if minutes is None else NOW + timedelta(minutes=minutes),
    )


async def _locks(world: World, actor: Actor) -> SignInLocks:
    return await GetSignInLocks(_repos(world), get_access_guard()).handle(
        GetSignInLocksQuery(), actor
    )


def _at(minutes: int) -> datetime:
    return NOW + timedelta(minutes=minutes)


@time_machine.travel(NOW, tick=False)
async def test_nothing_locked(world: World, admin_actor: Actor) -> None:
    """A quiet instance reports every kind empty."""
    assert await _locks(world, admin_actor) == NOTHING


@time_machine.travel(NOW, tick=False)
async def test_each_kind_is_counted_with_its_first_and_last_end(
    world: World, admin_actor: Actor, make_user: MakeUser
) -> None:
    """Accounts, unknown names, both kinds of address and browsers, apart."""
    alice, bob = make_user("alice"), make_user("bob")
    for user in (alice, bob, make_user("carol")):
        await world.users.add(user)
    _lock(world, username_key("alice"), 10)
    _lock(world, user_id_key(bob.id), 20)
    _lock(world, username_key("mallory"), 5)
    _lock(world, username_key("root"), 15)
    _lock(world, ip_key("203.0.113.7"), 8)
    _lock(world, token_ip_key("203.0.113.8"), 12)
    _lock(world, device_key(uuid.uuid7()), 30)
    _lock(world, username_key("carol"), None)  # counting, not locked
    _lock(world, ip_key("203.0.113.9"), -1)  # its lock has ended

    locks = await _locks(world, admin_actor)

    assert locks == SignInLocks(
        accounts=LockGroup(count=2, first_ends_at=_at(10), last_ends_at=_at(20)),
        unknown_names=LockGroup(count=2, first_ends_at=_at(5), last_ends_at=_at(15)),
        addresses=LockGroup(count=2, first_ends_at=_at(8), last_ends_at=_at(12)),
        browsers=LockGroup(count=1, first_ends_at=_at(30), last_ends_at=_at(30)),
    )


@time_machine.travel(NOW, tick=False)
async def test_an_account_counts_once_until_its_later_lock(
    world: World, admin_actor: Actor, make_user: MakeUser
) -> None:
    """Both counters locked: one account, ending when the later one does."""
    alice = make_user("alice")
    await world.users.add(alice)
    _lock(world, username_key("alice"), 10)
    _lock(world, user_id_key(alice.id), 25)

    locks = await _locks(world, admin_actor)

    assert locks.accounts == LockGroup(
        count=1, first_ends_at=_at(25), last_ends_at=_at(25)
    )
    assert locks.unknown_names == LockGroup()


async def test_only_those_who_may_list_accounts_see_it(
    world: World, admin_actor: Actor
) -> None:
    """A member is refused, and so is an admin's token without the permission."""
    with pytest.raises(ForbiddenError):
        await _locks(world, MEMBER)
    token = Actor(id=admin_actor.id, roles=admin_actor.roles, grants=frozenset())
    with pytest.raises(ForbiddenError):
        await _locks(world, token)
    allowed = Actor(
        id=admin_actor.id,
        roles=admin_actor.roles,
        grants=frozenset({"identity:user:list"}),
    )
    assert await _locks(world, allowed) == NOTHING


async def _list(world: World, actor: Actor, **query: object) -> list[str]:
    page = await ListUsers(_repos(world), get_access_guard()).handle(
        ListUsersQuery(**query),  # type: ignore[arg-type]
        actor,
    )
    return [item.user.username for item in page.items]


@time_machine.travel(NOW, tick=False)
async def test_the_list_shows_either_lock_and_filters_by_it(
    world: World, admin_actor: Actor, make_user: MakeUser
) -> None:
    """A password-change lock shows too; `locked` narrows, with search and paging."""
    alice, bob = make_user("alice"), make_user("bob")
    for user in (alice, bob, make_user("carol"), make_user("dave")):
        await world.users.add(user)
    _lock(world, username_key("alice"), 10)
    _lock(world, user_id_key(bob.id), 20)

    page = await ListUsers(_repos(world), get_access_guard()).handle(
        ListUsersQuery(), admin_actor
    )
    shown = {item.user.username: item.locked_until for item in page.items}
    assert shown["alice"] == _at(10)
    assert shown["bob"] == _at(20)
    assert shown["carol"] is None

    assert await _list(world, admin_actor, locked=True) == ["alice", "bob"]
    assert await _list(world, admin_actor, locked=False) == ["carol", "dave"]
    assert await _list(world, admin_actor, locked=True, q="bo") == ["bob"]
    assert await _list(world, admin_actor, locked=True, limit=1) == ["alice"]
