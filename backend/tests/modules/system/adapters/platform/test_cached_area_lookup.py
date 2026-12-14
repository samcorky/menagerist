"""Outlines are remembered, and lookups kept to one a second."""

from typing import TYPE_CHECKING

import pytest
import time_machine

from app.modules.system.adapters.platform.cached_area_lookup import CachedAreaLookup
from app.modules.system.adapters.platform.in_memory_area_lookup import (
    InMemoryAreaLookup,
)
from app.modules.system.domain.places import AreaMatch
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStoreError,
)

if TYPE_CHECKING:
    from datetime import timedelta

WOOD = AreaMatch(
    label="A wood",
    outline=((((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0)),),),
)


async def test_the_same_name_is_asked_once() -> None:
    """Spacing and case make no difference."""
    inner = InMemoryAreaLookup([WOOD])
    lookup = CachedAreaLookup(inner, InMemoryShortLivedStore(), source="a")

    assert await lookup.search("wood") == [WOOD]
    assert await lookup.search("  WOOD ") == [WOOD]

    assert inner.asked == ["wood"]


class _Broken(InMemoryShortLivedStore):
    async def get(self, namespace: str, key: str) -> JsonValue:
        raise ShortLivedStoreError

    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        raise ShortLivedStoreError


async def test_without_the_cache_it_still_answers() -> None:
    """The service is asked again."""
    inner = InMemoryAreaLookup([WOOD])
    lookup = CachedAreaLookup(inner, _Broken(), source="a")

    with time_machine.travel("2026-12-13T10:00:00+00:00", tick=False):
        assert await lookup.search("wood") == [WOOD]


@pytest.mark.parametrize("stored", ["text", [["label only"]]])
async def test_something_else_in_the_cache_is_not_believed(stored: JsonValue) -> None:
    """It is asked for again."""

    class Odd(InMemoryShortLivedStore):
        async def get(self, namespace: str, key: str) -> JsonValue:
            return stored

    inner = InMemoryAreaLookup([WOOD])

    assert await CachedAreaLookup(inner, Odd(), source="a").search("wood") == [WOOD]
