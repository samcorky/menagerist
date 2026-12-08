"""DELETE enrichment cache routes (all sources, or one): administrators only."""

import uuid

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import get_provider_registry
from app.modules.enrichment.adapters.providers.cached_provider import cache_namespace
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.platform.short_lived_store import get_short_lived_store
from app.shared_kernel.actor import Actor
from app.shared_kernel.short_lived_store import InMemoryShortLivedStore

ADMIN = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))
MEMBER = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))


def _client(actor: Actor) -> tuple[TestClient, InMemoryShortLivedStore]:
    films = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films", label="Films", kinds=(RecordKind(key="movie", label="Films"),)
        ),
        {"movie": {}},
    )
    store = InMemoryShortLivedStore()
    app = create_app()
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry([films])
    app.dependency_overrides[get_current_actor] = lambda: actor
    app.dependency_overrides[get_short_lived_store] = lambda: store
    return TestClient(app), store


async def _fill(store: InMemoryShortLivedStore) -> None:
    from datetime import timedelta

    await store.put(cache_namespace("films"), "a", 1, ttl=timedelta(hours=1))
    await store.put(cache_namespace("films"), "b", 1, ttl=timedelta(hours=1))


def test_an_administrator_clears_one_source_and_is_told_how_many_went() -> None:
    """A count and the number of sources: never what was cached."""
    import asyncio

    client, store = _client(ADMIN)
    asyncio.run(_fill(store))

    response = client.delete("/api/v1/enrichment/providers/films/cache")

    assert response.status_code == 200, response.text
    assert response.json() == {"entries": 2, "sources": 1}


def test_an_administrator_clears_every_source_at_once() -> None:
    """With no source named, all of them."""
    import asyncio

    client, store = _client(ADMIN)
    asyncio.run(_fill(store))

    response = client.delete("/api/v1/enrichment/cache")

    assert response.status_code == 200, response.text
    assert response.json() == {"entries": 2, "sources": 1}


def test_an_unknown_source_is_a_plain_not_found() -> None:
    """Nothing is cleared for a mistyped key."""
    response = _client(ADMIN)[0].delete("/api/v1/enrichment/providers/nope/cache")

    assert response.status_code == 404


def test_a_member_cannot_clear_a_cache() -> None:
    """Both routes are refused, and nothing is cleared."""
    import asyncio

    client, store = _client(MEMBER)
    asyncio.run(_fill(store))

    one = client.delete("/api/v1/enrichment/providers/films/cache")
    every = client.delete("/api/v1/enrichment/cache")

    assert one.status_code == 403
    assert every.status_code == 403
    assert asyncio.run(store.get(cache_namespace("films"), "a")) == 1
