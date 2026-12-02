"""One contract for every short-lived store: the in-memory one and the Postgres one.

Each test runs against both, so neither can drift from the port. Expiry uses real,
very short times because the Postgres adapter reads the database's clock.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import time_machine
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.platform.short_lived_store import PostgresShortLivedStore, ShortLivedEntryModel
from app.shared_kernel.short_lived_store import (
    MAX_NAME_LENGTH,
    MAX_VALUE_BYTES,
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStore,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

SHORT = timedelta(milliseconds=60)
LONG = timedelta(hours=1)
PAUSE = 0.2


@pytest.fixture(
    params=[
        "in_memory",
        pytest.param("postgres", marks=pytest.mark.integration),
    ]
)
def database_url(request: pytest.FixtureRequest) -> str | None:
    """The migrated database for the Postgres run, resolved before any event loop."""
    if request.param == "in_memory":
        return None
    return str(request.getfixturevalue("postgres_url"))


@pytest.fixture
async def store(database_url: str | None) -> AsyncIterator[ShortLivedStore]:
    """Each implementation, empty."""
    if database_url is None:
        yield InMemoryShortLivedStore()
        return
    engine = create_async_engine(database_url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.execute(delete(ShortLivedEntryModel))
    yield PostgresShortLivedStore(async_sessionmaker(engine, expire_on_commit=False))
    async with engine.begin() as connection:
        await connection.execute(delete(ShortLivedEntryModel))
    await engine.dispose()


async def test_a_stored_value_is_read_back(store: ShortLivedStore) -> None:
    """A value comes back as the JSON it was stored as."""
    value: JsonValue = {"title": "Dune", "pages": [1, 2.5, None, True]}

    await store.put("books", "isbn:1", value, ttl=LONG)

    assert await store.get("books", "isbn:1") == value


async def test_a_missing_value_is_none(store: ShortLivedStore) -> None:
    """Nothing stored means nothing returned."""
    assert await store.get("books", "absent") is None


async def test_a_put_replaces_the_earlier_value(store: ShortLivedStore) -> None:
    """The second value wins."""
    await store.put("books", "k", "first", ttl=LONG)
    await store.put("books", "k", "second", ttl=LONG)

    assert await store.get("books", "k") == "second"


async def test_namespaces_and_keys_are_separate(store: ShortLivedStore) -> None:
    """The same key in two namespaces is two entries."""
    await store.put("a", "k", 1, ttl=LONG)
    await store.put("b", "k", 2, ttl=LONG)
    await store.put("a", "other", 3, ttl=LONG)

    assert [await store.get("a", "k"), await store.get("b", "k")] == [1, 2]
    assert await store.get("a", "other") == 3


async def test_a_value_expires(store: ShortLivedStore) -> None:
    """After its time to live the value is gone."""
    await store.put("books", "k", "x", ttl=SHORT)
    await asyncio.sleep(PAUSE)

    assert await store.get("books", "k") is None


async def test_hits_count_up_within_a_window(store: ShortLivedStore) -> None:
    """Each hit returns the next number."""
    counts = [(await store.hit("rate", "k", window=LONG)).count for _ in range(3)]

    assert counts == [1, 2, 3]


async def test_a_new_window_starts_again_at_one(store: ShortLivedStore) -> None:
    """A hit after the window ended counts from 1."""
    await store.hit("rate", "k", window=SHORT)
    await store.hit("rate", "k", window=SHORT)
    await asyncio.sleep(PAUSE)

    assert (await store.hit("rate", "k", window=LONG)).count == 1
    assert (await store.hit("rate", "k", window=LONG)).count == 2


async def test_a_hit_says_how_long_the_window_has_left(
    store: ShortLivedStore,
) -> None:
    """The time left is positive and no more than the window."""
    first = await store.hit("rate", "k", window=LONG)
    second = await store.hit("rate", "k", window=LONG)

    assert timedelta(0) < second.resets_in <= first.resets_in <= LONG


async def test_each_key_counts_on_its_own(store: ShortLivedStore) -> None:
    """Two keys never share a count."""
    await store.hit("rate", "a", window=LONG)
    await store.hit("rate", "a", window=LONG)

    assert (await store.hit("rate", "b", window=LONG)).count == 1


async def test_delete_forgets_one_entry_at_once(store: ShortLivedStore) -> None:
    """A value, or a count, is gone straight away; others stay."""
    await store.put("n", "a", 1, ttl=LONG)
    await store.put("n", "b", 2, ttl=LONG)
    await store.hit("rate", "k", window=LONG)

    await store.delete("n", "a")
    await store.delete("rate", "k")
    await store.delete("n", "never-stored")

    assert await store.get("n", "a") is None
    assert await store.get("n", "b") == 2
    assert (await store.hit("rate", "k", window=LONG)).count == 1


async def test_clear_forgets_a_whole_namespace(store: ShortLivedStore) -> None:
    """Only the named namespace is emptied, and the count is returned."""
    await store.put("n", "a", 1, ttl=LONG)
    await store.put("n", "b", 2, ttl=LONG)
    await store.put("other", "a", 3, ttl=LONG)

    assert await store.clear("n") == 2
    assert await store.get("n", "a") is None
    assert await store.get("other", "a") == 3
    assert await store.clear("n") == 0


async def test_sweep_removes_only_what_has_expired(store: ShortLivedStore) -> None:
    """The count is of expired entries; live ones stay."""
    # Every put sweeps too, so the expired entry is stored last: on a loaded machine
    # a put after it could otherwise sweep it before the sweep under test.
    await store.put("books", "new", 2, ttl=LONG)
    await store.put("books", "old", 1, ttl=SHORT)
    await asyncio.sleep(PAUSE)

    assert await store.sweep() >= 1
    assert await store.get("books", "new") == 2
    assert await store.sweep() == 0


@pytest.mark.parametrize(
    ("namespace", "key"),
    [("", "k"), ("n", ""), ("x" * (MAX_NAME_LENGTH + 1), "k"), ("n", "x" * 201)],
)
async def test_an_empty_or_long_name_is_refused(
    store: ShortLivedStore, namespace: str, key: str
) -> None:
    """Names are bounded so a key cannot become a place to hide data."""
    with pytest.raises(ValueError, match="1 to"):
        await store.put(namespace, key, 1, ttl=LONG)
    with pytest.raises(ValueError, match="1 to"):
        await store.hit(namespace, key, window=LONG)


@pytest.mark.parametrize("duration", [timedelta(0), timedelta(seconds=-1)])
async def test_a_time_that_is_not_positive_is_refused(
    store: ShortLivedStore, duration: timedelta
) -> None:
    """A value that has already expired, or a window of nothing, is a mistake."""
    with pytest.raises(ValueError, match="positive"):
        await store.put("n", "k", 1, ttl=duration)
    with pytest.raises(ValueError, match="positive"):
        await store.hit("n", "k", window=duration)


async def test_a_value_that_is_too_large_is_refused(store: ShortLivedStore) -> None:
    """The cap keeps the store small."""
    with pytest.raises(ValueError, match="at most"):
        await store.put("n", "k", "x" * MAX_VALUE_BYTES, ttl=LONG)


async def test_a_value_that_is_not_json_is_refused(store: ShortLivedStore) -> None:
    """Only JSON is stored."""
    not_json: JsonValue = datetime.now()  # type: ignore[assignment]
    with pytest.raises(ValueError, match="JSON"):
        await store.put("n", "k", not_json, ttl=LONG)


async def test_changing_the_passed_value_does_not_change_the_stored_one(
    store: ShortLivedStore,
) -> None:
    """The store keeps its own copy."""
    value: dict[str, JsonValue] = {"a": 1}
    await store.put("n", "k", value, ttl=LONG)
    value["a"] = 2

    assert await store.get("n", "k") == {"a": 1}


async def test_the_in_memory_store_ages_with_time_machine() -> None:
    """A test can age entries without waiting."""
    store = InMemoryShortLivedStore()
    with time_machine.travel(datetime(2026, 1, 1, tzinfo=UTC), tick=False) as clock:
        await store.put("n", "k", 1, ttl=timedelta(minutes=1))

        clock.shift(timedelta(minutes=2))

        assert await store.get("n", "k") is None
