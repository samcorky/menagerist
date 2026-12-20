"""Syncing and reading what the app remembers, on the in-memory store."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

import pytest
import time_machine

from app.modules.memory.adapters.persistence.in_memory_memory_repository import (
    InMemoryMemoryRepository,
)
from app.modules.memory.adapters.persistence.unit_of_work import (
    create_in_memory_memory_uow,
)
from app.modules.memory.application.get_my_memory import GetMyMemory, GetMyMemoryQuery
from app.modules.memory.application.sync_memory_list import (
    OfferedEntry,
    SyncMemoryList,
    SyncMemoryListCommand,
)
from app.modules.memory.domain.errors import (
    InvalidMemoryEntryError,
    UnknownMemoryListError,
)
from app.modules.memory.domain.memory import MAX_OFFERED
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

NOON = datetime(2026, 12, 20, 12, tzinfo=UTC)


@pytest.fixture
def repo() -> InMemoryMemoryRepository:
    """One store shared by every person in a test."""
    return InMemoryMemoryRepository()


def _actor(user_id: UUID | None = None) -> Actor:
    return Actor(id=user_id or uuid7(), roles=frozenset({"member"}))


def _sync(repo: InMemoryMemoryRepository) -> SyncMemoryList:
    return SyncMemoryList(create_in_memory_memory_uow(repo), InMemoryAccessGuard())


def _search(text: str, *, removed: bool = False) -> OfferedEntry:
    return OfferedEntry(
        key=text.lower(), value={} if removed else {"text": text}, removed=removed
    )


async def _keys(
    repo: InMemoryMemoryRepository, actor: Actor, *entries: OfferedEntry
) -> list[str]:
    result = await _sync(repo).handle(
        SyncMemoryListCommand(list_key="palette.searches", entries=entries), actor
    )
    return [e.key for e in result]


@time_machine.travel(NOON, tick=False)
async def test_entries_come_back_newest_first_stamped_with_the_servers_time(
    repo: InMemoryMemoryRepository,
) -> None:
    """The last named is newest, a microsecond after the one before it."""
    actor = _actor()

    result = await _sync(repo).handle(
        SyncMemoryListCommand(
            list_key="palette.searches",
            entries=[_search("Alien"), _search("Dune")],
        ),
        actor,
    )

    assert [e.key for e in result] == ["dune", "alien"]
    assert result[0].at == NOON + timedelta(microseconds=1)
    assert result[1].at == NOON


async def test_a_repeated_search_moves_up_instead_of_doubling(
    repo: InMemoryMemoryRepository,
) -> None:
    """The same key is one entry, refreshed."""
    actor = _actor()
    await _keys(repo, actor, _search("Alien"), _search("Dune"))

    assert await _keys(repo, actor, _search("Alien")) == ["alien", "dune"]


async def test_the_oldest_past_the_limit_are_dropped(
    repo: InMemoryMemoryRepository,
) -> None:
    """A list keeps its limit, newest first, and the rest are gone from the store."""
    actor = _actor()
    names = [f"q{n}" for n in range(9)]

    kept = await _keys(repo, actor, *[_search(n) for n in names])

    assert kept == ["q8", "q7", "q6", "q5", "q4", "q3"]
    assert len(await repo.in_list(actor.id, "palette.searches")) == 6


async def test_a_forgotten_entry_stays_as_a_mark_and_is_not_brought_back_by_a_read(
    repo: InMemoryMemoryRepository,
) -> None:
    """Forgetting writes a mark with no value, which a device acts on."""
    actor = _actor()
    await _keys(repo, actor, _search("Dune"))

    result = await _sync(repo).handle(
        SyncMemoryListCommand(
            list_key="palette.searches", entries=[_search("Dune", removed=True)]
        ),
        actor,
    )

    assert [(e.key, e.removed, e.value) for e in result] == [("dune", True, {})]
    again = await _keys(repo, actor)
    assert again == ["dune"]


async def test_nothing_offered_just_reads_the_list(
    repo: InMemoryMemoryRepository,
) -> None:
    """An empty sync returns what is held and changes nothing."""
    actor = _actor()
    await _keys(repo, actor, _search("Dune"))

    assert await _keys(repo, actor) == ["dune"]


async def test_one_person_never_sees_or_changes_anothers(
    repo: InMemoryMemoryRepository,
) -> None:
    """Lists are kept by owner."""
    alice, bob = _actor(), _actor()
    await _keys(repo, alice, _search("Dune"))

    assert await _keys(repo, bob) == []
    await _keys(repo, bob, _search("Alien"))
    assert await _keys(repo, alice) == ["dune"]


async def test_a_bad_entry_saves_nothing(repo: InMemoryMemoryRepository) -> None:
    """Every entry is checked before any is written."""
    actor = _actor()

    with pytest.raises(InvalidMemoryEntryError, match="missing text"):
        await _keys(
            repo, actor, _search("Dune"), OfferedEntry(key="x", value={}, removed=False)
        )
    with pytest.raises(InvalidMemoryEntryError, match="key must be"):
        await _keys(repo, actor, OfferedEntry(key="", value={}, removed=True))

    assert await repo.list_all(actor.id) == []


async def test_an_unknown_list_and_an_oversized_sync_are_refused(
    repo: InMemoryMemoryRepository,
) -> None:
    """A name that is not a list is not found, and a request stays small."""
    with pytest.raises(UnknownMemoryListError):
        await _sync(repo).handle(
            SyncMemoryListCommand(list_key="palette.nope", entries=[]), _actor()
        )
    with pytest.raises(InvalidMemoryEntryError, match="at most"):
        await _keys(repo, _actor(), *[_search(f"q{n}") for n in range(MAX_OFFERED + 1)])


async def test_reading_everything_groups_each_list_newest_first(
    repo: InMemoryMemoryRepository,
) -> None:
    """Only lists with entries appear."""
    actor = _actor()
    await _keys(repo, actor, _search("Alien"), _search("Dune"))
    await _sync(repo).handle(
        SyncMemoryListCommand(
            list_key="name_matches.dismissed",
            entries=[OfferedEntry(key="a:b", value={}, removed=False)],
        ),
        actor,
    )

    lists = await GetMyMemory(repo, InMemoryAccessGuard()).handle(
        GetMyMemoryQuery(), actor
    )

    assert {k: [e.key for e in v] for k, v in lists.items()} == {
        "name_matches.dismissed": ["a:b"],
        "palette.searches": ["dune", "alien"],
    }
