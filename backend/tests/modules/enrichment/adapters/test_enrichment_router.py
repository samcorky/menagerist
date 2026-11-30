import uuid
from typing import TYPE_CHECKING, Any, cast

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.enrichment_item_types import (
    get_enrichment_item_types,
)
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_enrichment_repos,
    get_enrichment_uow,
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from fastapi import FastAPI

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


FILM = TypeRef(
    id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset({"year"})
)
ITEM = uuid.uuid4()


def _sources_client(
    enabled: list[str],
    films: InMemoryEnrichmentProvider,
    books: InMemoryEnrichmentProvider,
) -> TestClient:
    """The app over in-memory repositories, with Alice owning one type and item."""
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
    )
    item_types = InMemoryItemTypes()
    item_types.add_type(ALICE.id, FILM)
    item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
    client = _client(enabled, films, books)
    app = cast("FastAPI", client.app)
    app.dependency_overrides[get_enrichment_uow] = lambda: (
        create_in_memory_enrichment_uow(repos)
    )
    app.dependency_overrides[get_enrichment_repos] = lambda: repos
    app.dependency_overrides[get_enrichment_item_types] = lambda: item_types
    return client


def _put(client: TestClient, sources: list[dict[str, object]]) -> Any:  # noqa: ANN401
    return client.put(
        f"/api/v1/enrichment/types/{FILM.id}/sources", json={"sources": sources}
    )


def test_the_sources_a_type_is_given_are_read_back_and_make_the_button_appear(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Choose a source for a type and its items are offered it."""
    client = _sources_client(["films"], films, books)

    choice: dict[str, object] = {
        "provider": "films",
        "kind": "movie",
        "mapping": {"released": "year"},
    }
    saved = _put(client, [choice])
    listed = client.get(f"/api/v1/enrichment/types/{FILM.id}/sources")
    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources")

    assert saved.status_code == 200
    assert listed.json() == saved.json()
    assert saved.json() == [
        {
            "provider": "films",
            "provider_label": "Film database",
            "kind": "movie",
            "kind_label": "Movies",
            "mapping": {"released": "year"},
            "enabled": True,
        }
    ]
    assert offered.json() == [
        {
            "provider": "films",
            "provider_label": "Film database",
            "kind": "movie",
            "kind_label": "Movies",
            "link": None,
        }
    ]


def test_a_type_with_no_source_offers_its_items_nothing(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """No button, and no error, for a type nobody has set up."""
    response = _sources_client(["films"], films, books).get(
        f"/api/v1/enrichment/items/{ITEM}/sources"
    )

    assert response.status_code == 200
    assert response.json() == []


def test_a_source_that_is_off_is_kept_but_not_offered(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Turning a source off hides the button without losing the choice."""
    client = _sources_client([], films, books)

    _put(client, [{"provider": "films", "kind": "movie"}])

    assert (
        client.get(f"/api/v1/enrichment/types/{FILM.id}/sources").json()[0]["enabled"]
        is False
    )
    assert client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json() == []


def test_an_unknown_kind_or_provider_is_refused_with_a_problem(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A mistake in the choice is a client error, never a server error."""
    client = _sources_client(["films"], films, books)

    wrong_kind = _put(client, [{"provider": "films", "kind": "book"}])
    wrong_provider = _put(client, [{"provider": "nope", "kind": "movie"}])
    wrong_field = _put(
        client,
        [{"provider": "films", "kind": "movie", "mapping": {"released": "missing"}}],
    )

    assert wrong_kind.status_code == 400
    assert wrong_provider.status_code == 404
    assert wrong_field.status_code == 400
    assert wrong_kind.headers["content-type"].startswith("application/problem+json")


def test_another_persons_type_and_item_are_not_found(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Someone else's ids answer 404 and reveal nothing."""
    client = _sources_client(["films"], films, books)
    app = cast("FastAPI", client.app)
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
    app.dependency_overrides[get_current_actor] = lambda: bob

    assert _put(client, []).status_code == 404
    assert client.get(f"/api/v1/enrichment/types/{FILM.id}/sources").status_code == 404
    assert client.get(f"/api/v1/enrichment/items/{ITEM}/sources").status_code == 404


def test_a_body_with_an_unknown_field_is_rejected(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Requests reject what they do not know."""
    response = _sources_client(["films"], films, books).put(
        f"/api/v1/enrichment/types/{FILM.id}/sources",
        json={"sources": [], "extra": 1},
    )

    assert response.status_code == 422
