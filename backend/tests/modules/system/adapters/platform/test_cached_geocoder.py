"""Answers are remembered and lookups kept to one a second."""

from typing import TYPE_CHECKING

import pytest
import time_machine

from app.modules.system.adapters.platform.cached_geocoder import CachedGeocoder
from app.modules.system.adapters.platform.in_memory_geocoder import InMemoryGeocoder
from app.modules.system.domain.places import AddressLookupBusyError, PlaceMatch
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStoreError,
    WindowCount,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import timedelta

TRURO = PlaceMatch(lat=50.26, lon=-5.05, label="Truro")


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """Waiting moves the clock on instead of taking time."""
    waits: list[float] = []
    with time_machine.travel("2026-12-11T10:00:00+00:00", tick=False) as traveller:

        async def sleep(seconds: float) -> None:
            waits.append(seconds)
            traveller.shift(seconds)

        monkeypatch.setattr("asyncio.sleep", sleep)
        yield waits


async def test_the_same_question_is_asked_once() -> None:
    """Spacing and case make no difference, and nowhere is remembered too."""
    inner = InMemoryGeocoder([TRURO])
    geocoder = CachedGeocoder(inner, InMemoryShortLivedStore(), source="a")

    assert await geocoder.search("Truro") == [TRURO]
    assert await geocoder.search("  TRURO ") == [TRURO]
    assert await geocoder.reverse(50.26, -5.05) == TRURO
    assert await geocoder.reverse(50.26, -5.05) == TRURO
    assert await geocoder.reverse(0, 0) is None
    assert await geocoder.reverse(0, 0) is None

    assert inner.asked == ["Truro", "50.26,-5.05", "0,0"]


async def test_a_second_lookup_waits_for_the_next_second(slept: list[float]) -> None:
    """One a second leaves the server."""
    geocoder = CachedGeocoder(InMemoryGeocoder(), InMemoryShortLivedStore(), source="a")

    await geocoder.search("one")
    await geocoder.search("two")

    assert len(slept) == 1


async def test_a_queue_too_long_says_to_try_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rather than holding the request open."""
    geocoder = CachedGeocoder(InMemoryGeocoder(), InMemoryShortLivedStore(), source="a")

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr("asyncio.sleep", no_wait)
    await geocoder.search("one")

    with pytest.raises(AddressLookupBusyError):
        await geocoder.search("two")


class _BrokenStore(InMemoryShortLivedStore):
    async def get(self, namespace: str, key: str) -> JsonValue:
        raise ShortLivedStoreError

    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        raise ShortLivedStoreError

    async def hit(self, namespace: str, key: str, *, window: timedelta) -> WindowCount:
        raise ShortLivedStoreError


async def test_a_store_that_is_down_does_not_stop_a_lookup(
    slept: list[float],
) -> None:
    """No cache, and the rate is kept in this process."""
    geocoder = CachedGeocoder(InMemoryGeocoder([TRURO]), _BrokenStore(), source="a")

    assert await geocoder.search("Truro") == [TRURO]
    assert await geocoder.search("Truro") == [TRURO]
    assert len(slept) == 1


async def test_a_stored_answer_that_is_not_one_is_asked_again() -> None:
    """Something else's value under the same address is ignored."""

    class Odd(InMemoryShortLivedStore):
        async def get(self, namespace: str, key: str) -> JsonValue:
            return [["not", "a place"]]

    inner = InMemoryGeocoder([TRURO])

    assert await CachedGeocoder(inner, Odd(), source="a").search("Truro") == [TRURO]
