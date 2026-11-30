import uuid
from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))


def _client(
    enabled: list[str],
    films: InMemoryEnrichmentProvider,
    books: InMemoryEnrichmentProvider,
) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry(
        [films, books]
    )
    app.dependency_overrides[get_provider_settings] = lambda: InMemoryProviderSettings(
        enabled
    )
    app.dependency_overrides[get_current_actor] = lambda: ALICE
    return TestClient(app)


def test_a_new_install_lists_no_sources(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Every source is off until an administrator turns it on."""
    response = _client([], films, books).get("/api/v1/enrichment/providers")

    assert response.status_code == 200
    assert response.json() == []


def test_it_lists_the_sources_that_are_on_with_what_they_search(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source that is on is listed with its kinds, and one that is off is not."""
    response = _client(["films"], films, books).get("/api/v1/enrichment/providers")

    assert response.status_code == 200
    assert response.json() == [
        {
            "key": "films",
            "label": "Film database",
            "needs_api_key": True,
            "kinds": [
                {"key": "movie", "label": "Movies"},
                {"key": "person", "label": "People"},
            ],
        }
    ]


def test_open_library_is_listed_only_when_turned_on() -> None:
    """The real registry has Open Library; it shows once an administrator enables it."""
    off = _real_client(InMemoryProviderSettings())
    on = _real_client(InMemoryProviderSettings(["open_library"]))

    assert off.get("/api/v1/enrichment/providers").json() == []
    assert on.get("/api/v1/enrichment/providers").json() == [
        {
            "key": "open_library",
            "label": "Open Library",
            "needs_api_key": False,
            "kinds": [{"key": "book", "label": "Books"}],
        }
    ]


def _real_client(settings: InMemoryProviderSettings) -> TestClient:
    """The app with its real provider registry and the given on/off switches."""
    app = create_app()
    app.dependency_overrides[get_provider_settings] = lambda: settings
    app.dependency_overrides[get_current_actor] = lambda: ALICE
    return TestClient(app)
