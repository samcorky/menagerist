from datetime import timedelta
from typing import Any

import pytest

from app.modules.enrichment.adapters.persistence.in_memory_source_health_log import (
    InMemorySourceHealthLog,
)
from app.modules.enrichment.adapters.persistence.short_lived_source_health_log import (
    NAMESPACE,
    ShortLivedSourceHealthLog,
)
from app.modules.enrichment.domain.source_health import SourceFailure, SourceHealth
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    ShortLivedStoreError,
)


@pytest.fixture(params=["store", "memory"])
def log(request: pytest.FixtureRequest) -> Any:  # noqa: ANN401
    """Each implementation."""
    if request.param == "store":
        return ShortLivedSourceHealthLog(InMemoryShortLivedStore())
    return InMemorySourceHealthLog()


async def test_outcomes_are_kept_per_source(log: Any) -> None:  # noqa: ANN401
    """A failure, then a success, read back for that source only."""
    await log.failed("tmdb", SourceFailure.KEY_REJECTED)
    await log.failed("tmdb", SourceFailure.KEY_REJECTED)
    await log.succeeded("open_library")

    tmdb = await log.read("tmdb")
    assert tmdb.failure_streak == 2
    assert tmdb.last_failure is SourceFailure.KEY_REJECTED
    assert tmdb.last_success_at is None
    assert (await log.read("open_library")).last_success_at is not None
    assert await log.read("never") == SourceHealth()


async def test_an_entry_of_the_wrong_shape_reads_as_empty() -> None:
    """Whatever is in the store, reading it never fails."""
    store = InMemoryShortLivedStore()
    log = ShortLivedSourceHealthLog(store)
    hour = timedelta(hours=1)
    await store.put(NAMESPACE, "a", "nonsense", ttl=hour)
    await store.put(
        NAMESPACE,
        "b",
        {
            "last_success_at": "not a time",
            "last_failure_at": 7,
            "last_failure": "on-fire",
            "failure_streak": -3,
        },
        ttl=hour,
    )

    assert await log.read("a") == SourceHealth()
    assert await log.read("b") == SourceHealth()


class _BrokenStore(InMemoryShortLivedStore):
    async def get(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError

    async def put(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError


async def test_a_store_that_cannot_be_reached_drops_the_outcome() -> None:
    """Recording never fails the lookup it records."""
    log = ShortLivedSourceHealthLog(_BrokenStore())

    await log.failed("tmdb", SourceFailure.TIMEOUT)
    await log.succeeded("tmdb")

    assert await log.read("tmdb") == SourceHealth()
