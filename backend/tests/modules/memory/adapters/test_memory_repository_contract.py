"""The repository contract for both adapters, and the migration that fills it."""

import importlib
import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid7

import pytest
from sqlalchemy import text

from app.modules.memory.adapters.persistence.in_memory_memory_repository import (
    InMemoryMemoryRepository,
)
from app.modules.memory.adapters.persistence.unit_of_work import build_memory_repos
from app.modules.memory.domain.memory import MemoryEntry

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.memory.ports.memory_repository import MemoryRepository


NOON = datetime(2026, 12, 20, 12, tzinfo=UTC)


@pytest.fixture(
    params=["memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def entries(request: pytest.FixtureRequest) -> MemoryRepository:
    """Exercise the same contract against both implementations."""
    if request.param == "memory":
        return InMemoryMemoryRepository()
    return build_memory_repos(request.getfixturevalue("db_session")).entries


def _entry(
    owner: UUID, key: str = "dune", list_key: str = "palette.searches"
) -> MemoryEntry:
    return MemoryEntry.create(
        owner_id=owner,
        list_key=list_key,
        key=key,
        value={"text": key},
        at=NOON,
        removed=False,
    )


async def test_an_entry_round_trips(entries: MemoryRepository) -> None:
    """Every field comes back as saved."""
    owner = uuid7()
    saved = _entry(owner)
    await entries.save(saved)

    (got,) = await entries.in_list(owner, "palette.searches")

    assert (got.id, got.key, got.value, got.at, got.removed) == (
        saved.id,
        "dune",
        {"text": "dune"},
        NOON,
        False,
    )


async def test_saving_again_replaces_the_entry_at_its_address(
    entries: MemoryRepository,
) -> None:
    """One row per person, list and key."""
    owner = uuid7()
    await entries.save(_entry(owner))
    again = _entry(owner)
    again.offer({}, NOON.replace(hour=13), removed=True)
    await entries.save(again)

    (got,) = await entries.in_list(owner, "palette.searches")

    assert got.removed
    assert got.value == {}
    assert got.at == NOON.replace(hour=13)


async def test_lists_are_kept_apart_by_person_and_list(
    entries: MemoryRepository,
) -> None:
    """Reading one list or one person never shows another's."""
    alice, bob = uuid7(), uuid7()
    await entries.save(_entry(alice))
    await entries.save(_entry(alice, "a:b", "name_matches.dismissed"))
    await entries.save(_entry(bob, "other"))

    assert [e.key for e in await entries.in_list(alice, "palette.searches")] == ["dune"]
    assert {e.key for e in await entries.list_all(alice)} == {"dune", "a:b"}
    assert [e.key for e in await entries.list_all(bob)] == ["other"]


async def test_deleting_drops_only_the_named_entries(
    entries: MemoryRepository,
) -> None:
    """Other keys, lists and people are left alone, and an unknown key is harmless."""
    alice, bob = uuid7(), uuid7()
    for key in ("a", "b", "c"):
        await entries.save(_entry(alice, key))
    await entries.save(_entry(bob, "a"))

    await entries.delete(alice, "palette.searches", ["a", "c", "nope"])

    assert [e.key for e in await entries.in_list(alice, "palette.searches")] == ["b"]
    assert [e.key for e in await entries.in_list(bob, "palette.searches")] == ["a"]


@pytest.mark.integration
async def test_the_migration_moves_each_persons_settings_into_entries(
    db_session: AsyncSession,
) -> None:
    """Dismissed suggestions and the waiting page's last-opened time become entries."""
    migration = importlib.import_module(
        "app.alembic.versions.a7c3e9d5b1f4_memory_entries"
    )
    alice, bob = uuid7(), uuid7()
    stamp = NOON.isoformat()

    async def setting(owner: UUID, key: str, value: object) -> None:
        await db_session.execute(
            text(
                "INSERT INTO setting_values "
                + "(id, scope, owner_id, key, value, updated_at) "
                + "VALUES (:id, 'user', :owner, :key, CAST(:value AS jsonb), :at)"
            ),
            {
                "id": uuid7(),
                "owner": owner,
                "key": key,
                "value": json.dumps(value),
                "at": NOON,
            },
        )

    await setting(alice, "name_matches.dismissed", ["a:b", "c:d"])
    await setting(bob, "name_matches.dismissed", "not a list")
    await setting(alice, "enrichment_schedule.waiting_seen_at", stamp)
    await setting(bob, "enrichment_schedule.waiting_seen_at", "")
    await setting(alice, "datetime.first_day", "monday")

    await db_session.execute(text(migration.MOVE_DISMISSED))
    await db_session.execute(text(migration.MOVE_WAITING_SEEN))

    rows = (
        await db_session.execute(
            text(
                "SELECT owner_id, list_key, key, value FROM memory_entries "
                + "WHERE owner_id IN (:a, :b) ORDER BY list_key, key"
            ),
            {"a": alice, "b": bob},
        )
    ).all()
    assert [(r.owner_id, r.list_key, r.key, r.value) for r in rows] == [
        (alice, "name_matches.dismissed", "a:b", {}),
        (alice, "name_matches.dismissed", "c:d", {}),
        (alice, "sources.waiting_seen", "seen", {"at": stamp}),
    ]
