import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.enrichment_item_fields import (
    get_enrichment_item_fields,
)
from app.entrypoints.api.shared.bridges.enrichment_item_pictures import (
    get_enrichment_item_pictures,
)
from app.entrypoints.api.shared.bridges.enrichment_item_types import (
    get_enrichment_item_types,
)
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_enrichment_repos,
    get_enrichment_uow,
    get_provider_registry,
    get_provider_settings,
    get_undo_store,
)
from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_fields import (
    InMemoryItemFields,
)
from app.modules.enrichment.adapters.platform.in_memory_item_pictures import (
    InMemoryItemPictures,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.look_up_records import MAX_KINDS
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import (
    Candidate,
    ProviderImage,
    ProviderInfo,
    RecordKind,
    RelatedRecords,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.short_lived_store import InMemoryShortLivedStore

if TYPE_CHECKING:
    from fastapi import FastAPI
    from httpx2 import Response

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
    response = _client([], films, books).get("/api/v1/enrichment/sources")

    assert response.status_code == 200
    assert response.json() == []


def test_it_lists_the_sources_that_are_on_with_what_they_search(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source that is on is listed with its kinds, and one that is off is not."""
    response = _client(["films"], films, books).get("/api/v1/enrichment/sources")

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
            "attribution": None,
            "website": None,
            "pictures_saveable": False,
        }
    ]


def test_open_library_is_listed_only_when_turned_on() -> None:
    """The real registry has Open Library; it shows once an administrator enables it."""
    off = _real_client(InMemoryProviderSettings())
    on = _real_client(InMemoryProviderSettings(["open_library"]))

    assert off.get("/api/v1/enrichment/sources").json() == []
    assert on.get("/api/v1/enrichment/sources").json() == [
        {
            "key": "open_library",
            "label": "Open Library",
            "needs_api_key": False,
            "kinds": [
                {"key": "book", "label": "Books"},
                {"key": "author", "label": "Authors"},
            ],
            "attribution": (
                "Book and author data and covers come from Open Library, an open "
                + "catalogue run by the Internet Archive."
            ),
            "website": "https://openlibrary.org",
            "pictures_saveable": True,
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
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    item_types = InMemoryItemTypes()
    item_types.add_type(ALICE.id, FILM)
    item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
    item_fields = InMemoryItemFields()
    item_fields.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="Dune",
            description=None,
            tags=[],
            attributes={},
            version=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
            fields={
                "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
                "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
            },
        ),
    )
    client = _client(enabled, films, books)
    app = cast("FastAPI", client.app)
    app.dependency_overrides[get_enrichment_item_fields] = lambda: item_fields
    undo_store = InMemoryShortLivedStore()
    app.dependency_overrides[get_undo_store] = lambda: undo_store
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
            "field_rank": {},
        }
    ]
    assert offered.json() == [
        {
            "provider": "films",
            "provider_label": "Film database",
            "kind": "movie",
            "kind_label": "Movies",
            "link": None,
            "attribution": None,
            "search_hint": None,
            "gave": [],
            "gave_keys": [],
        }
    ]


def test_a_source_that_asks_for_a_credit_gives_it_with_its_hint(
    books: InMemoryEnrichmentProvider,
) -> None:
    """The credit and the hint a source words are passed on for the search to show."""
    credited = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films",
            label="Film database",
            kinds=(RecordKind(key="movie", label="Movies"),),
            attribution="Data from the film database.",
            search_hint="Or paste a link.",
        ),
        {},
    )
    client = _sources_client(["films"], credited, books)
    _put(client, [{"provider": "films", "kind": "movie", "mapping": {}}])

    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()

    assert offered[0]["attribution"] == "Data from the film database."
    assert offered[0]["search_hint"] == "Or paste a link."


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


def _set_up_films(client: TestClient) -> None:
    _put(client, [{"provider": "films", "kind": "movie"}])


def test_an_item_is_searched_linked_and_unlinked_through_the_routes(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The whole flow the Enrich button drives, ending with the item matched."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    found = client.post(
        f"/api/v1/enrichment/items/{ITEM}/search",
        json={"provider": "films", "text": "matrix"},
    )
    linked = client.put(
        f"/api/v1/enrichment/items/{ITEM}/links/films", json={"external_id": "m1"}
    )
    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()
    unlinked = client.delete(f"/api/v1/enrichment/items/{ITEM}/links/films")
    again = client.delete(f"/api/v1/enrichment/items/{ITEM}/links/films")

    assert [c["record"]["external_id"] for c in found.json()["records"]] == ["m1", "m2"]
    assert linked.status_code == 200
    assert (linked.json()["external_id"], linked.json()["kind"]) == ("m1", "movie")
    assert offered[0]["link"]["external_id"] == "m1"
    assert (unlinked.status_code, again.status_code) == (204, 204)
    after = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()
    assert after[0]["link"] is None


def test_a_result_with_a_picture_says_where_to_load_it(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The address is this server's own route for the source, never the source's."""
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"png")
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    found = client.post(
        f"/api/v1/enrichment/items/{ITEM}/search",
        json={"provider": "films", "text": "matrix"},
    ).json()["records"]

    assert [c["record"]["image_url"] for c in found] == [
        "/api/v1/enrichment/sources/films/images/m1",
        None,
    ]


def test_a_picture_is_served_with_its_type_and_may_be_kept_by_the_browser(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The bytes come back as the source gave them, for a day, and are not sniffed."""
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"png bytes")

    response = _client(["films"], films, books).get(
        "/api/v1/enrichment/sources/films/images/m1"
    )

    assert response.status_code == 200
    assert response.content == b"png bytes"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, max-age=86400"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_picture_that_is_not_there_or_a_source_that_is_off_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """An unknown reference is a 404; a source nobody turned on is not asked at all."""
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"png")

    missing = _client(["films"], films, books).get(
        "/api/v1/enrichment/sources/films/images/nope"
    )
    asked = films.calls
    off = _client([], films, books).get("/api/v1/enrichment/sources/films/images/m1")

    assert missing.status_code == 404
    assert off.status_code == 409
    assert films.calls == asked


def test_the_errors_of_the_flow_are_problems_with_the_right_status(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Blank text, an unused or off source, a missing record and a repeat link."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    search = f"/api/v1/enrichment/items/{ITEM}/search"
    link = f"/api/v1/enrichment/items/{ITEM}/links/films"

    blank = client.post(search, json={"provider": "films", "text": " "})
    unused = client.post(search, json={"provider": "books", "text": "dune"})
    missing = client.put(link, json={"external_id": "nope"})
    client.put(link, json={"external_id": "m1"})
    repeat = client.put(link, json={"external_id": "m1"})

    assert blank.status_code == 400
    assert unused.status_code == 400
    assert missing.status_code == 404
    assert repeat.status_code == 409
    assert repeat.headers["content-type"].startswith("application/problem+json")


def test_a_source_that_is_off_cannot_be_searched_but_can_be_unlinked(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The switch stops lookups, never letting go of a match."""
    client = _sources_client([], films, books)
    _set_up_films(client)

    searched = client.post(
        f"/api/v1/enrichment/items/{ITEM}/search",
        json={"provider": "films", "text": "matrix"},
    )
    unlinked = client.delete(f"/api/v1/enrichment/items/{ITEM}/links/films")

    assert searched.status_code == 409
    assert unlinked.status_code == 204
    assert films.calls == 0


def test_another_persons_item_is_not_found_for_search_link_and_unlink(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Someone else's item answers 404 for all three."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    app = cast("FastAPI", client.app)
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
    app.dependency_overrides[get_current_actor] = lambda: bob
    base = f"/api/v1/enrichment/items/{ITEM}"

    assert (
        client.post(
            f"{base}/search", json={"provider": "films", "text": "x"}
        ).status_code
        == 404
    )
    assert (
        client.put(f"{base}/links/films", json={"external_id": "m1"}).status_code == 404
    )
    assert client.delete(f"{base}/links/films").status_code == 404


def test_a_review_shows_each_field_against_the_item_and_changes_nothing(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The screen's data: what would be written, how it stands, what is ticked."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/review",
        json={"provider": "films", "external_id": "m1"},
    )
    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()

    assert response.status_code == 200
    body = response.json()
    assert (body["external_id"], body["kind"], body["linked"]) == ("m1", "movie", False)
    assert body["can_apply"] is True
    assert body["version"].startswith("2026-11-30T12:00:00")
    assert body["fields"] == {"name": "Name", "year": "Year"}
    assert body["rows"] == [
        {
            "source_field": "year",
            "value": 1999,
            "target": "year",
            "converted": "1999",
            "current": None,
            "status": "new",
            "ticked": True,
            "options": ["name", "year"],
            "new_kinds": ["number", "text", "partialdate"],
            "basis": "same_name",
            "needs_lookup": False,
        }
    ]
    assert offered[0]["link"] is None


def test_a_review_of_an_unlinked_item_needs_a_record_to_look_at(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """With no match and no chosen record there is nothing to show."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/review", json={"provider": "films"}
    )

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


def test_a_review_of_a_source_that_is_off_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The switch stops the lookup."""
    client = _sources_client([], films, books)
    _set_up_films(client)

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/review",
        json={"provider": "films", "external_id": "m1"},
    )

    assert response.status_code == 409
    assert films.calls == 0


def test_another_persons_item_cannot_be_reviewed(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Someone else's item answers 404 and reveals nothing."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    app = cast("FastAPI", client.app)
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
    app.dependency_overrides[get_current_actor] = lambda: bob

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/review",
        json={"provider": "films", "external_id": "m1"},
    )

    assert response.status_code == 404


def _apply(client: TestClient, **overrides: object) -> Any:  # noqa: ANN401
    body: dict[str, object] = {
        "provider": "films",
        "external_id": "m1",
        "version": "2026-11-30T12:00:00Z",
        "fields": [{"source_field": "year", "target": "year"}],
    }
    body.update(overrides)
    return client.post(f"/api/v1/enrichment/items/{ITEM}/apply", json=body)


def test_applying_writes_the_ticked_fields_and_matches_the_item(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The flow the review ends with: the item changes, and is matched."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = _apply(client, mapping={"year": "year"})
    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()
    sources = client.get(f"/api/v1/enrichment/types/{FILM.id}/sources").json()

    assert response.status_code == 200
    body = response.json()
    assert body["applied"] == ["year"]
    assert body["version"].startswith("2026-11-30T12:00:01")
    assert offered[0]["link"]["external_id"] == "m1"
    assert sources[0]["mapping"] == {"year": "year"}


def test_applying_to_an_item_that_changed_is_refused_with_409(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The review was made from an older version, so nothing is written."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = _apply(client, version="2026-01-01T00:00:00Z")

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert films.calls == 0


def test_applying_nothing_or_something_that_does_not_fit_is_a_400(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A selection the review never offered is refused."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    nothing = _apply(client, fields=[])
    unknown = _apply(client, fields=[{"source_field": "year", "target": "nowhere"}])

    assert (nothing.status_code, unknown.status_code) == (400, 400)


def test_applying_from_a_source_that_is_off_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The switch stops the write as well as the lookup."""
    client = _sources_client([], films, books)
    _set_up_films(client)

    assert _apply(client).status_code == 409
    assert films.calls == 0


def test_another_persons_item_cannot_be_applied_to(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Someone else's item answers 404 and reveals nothing."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    app = cast("FastAPI", client.app)
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
    app.dependency_overrides[get_current_actor] = lambda: bob

    assert _apply(client).status_code == 404


def test_a_body_with_an_unknown_field_is_a_422(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Requests reject what they do not know."""
    client = _sources_client(["films"], films, books)

    assert _apply(client, extra=1).status_code == 422


def test_an_apply_can_be_undone_through_the_routes(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Apply, get a token, undo with it, and the item is as it was."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    applied = _apply(client).json()

    undone = client.post(
        f"/api/v1/enrichment/items/{ITEM}/undo", json={"undo_id": applied["undo_id"]}
    )
    again = client.post(
        f"/api/v1/enrichment/items/{ITEM}/undo", json={"undo_id": applied["undo_id"]}
    )
    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()

    assert applied["undo_id"]
    assert undone.status_code == 200
    assert undone.json()["version"] > applied["version"]
    assert again.status_code == 404
    assert offered[0]["link"] is None


def test_an_undo_that_is_not_known_is_a_404_and_one_for_a_changed_item_a_409(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The two ways it can be refused."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    undo = f"/api/v1/enrichment/items/{ITEM}/undo"
    applied = _apply(client).json()

    unknown = client.post(undo, json={"undo_id": "nothing"})
    again = [{"source_field": "year", "target": "name"}]
    _apply(client, version=applied["version"], fields=again)
    stale = client.post(undo, json={"undo_id": applied["undo_id"]})

    assert unknown.status_code == 404
    assert stale.status_code == 409
    assert stale.headers["content-type"].startswith("application/problem+json")


def test_another_persons_item_cannot_be_undone(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Someone else's item answers 404 and reveals nothing."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    applied = _apply(client).json()
    app = cast("FastAPI", client.app)
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
    app.dependency_overrides[get_current_actor] = lambda: bob

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/undo", json={"undo_id": applied["undo_id"]}
    )

    assert response.status_code == 404


def test_a_review_can_be_asked_for_other_targets(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The screen asks again with what the person chose for a field."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/review",
        json={"provider": "films", "external_id": "m1", "mapping": {"year": "name"}},
    )

    assert response.status_code == 200
    [row] = response.json()["rows"]
    assert (row["target"], row["converted"]) == ("name", "1999")


def test_the_list_of_sources_carries_each_ones_credit() -> None:
    """A source that asks for a credit gives it, so a page can show it while on."""
    credited = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films",
            label="Film database",
            kinds=(RecordKind(key="movie", label="Movies"),),
            attribution="Data from the film database.",
            website="https://films.example",
        ),
        {},
    )
    other = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="other",
            label="Other",
            kinds=(RecordKind(key="x", label="X"),),
        ),
        {},
    )
    client = _client(["films"], credited, other)

    listed = client.get("/api/v1/enrichment/sources").json()

    assert [p["attribution"] for p in listed] == ["Data from the film database."]
    assert [p["website"] for p in listed] == ["https://films.example"]


def test_a_lookup_finds_records_at_the_sources_the_types_use(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """One group for each source and kind a type uses, and nothing is linked."""
    client = _sources_client(["films", "books"], films, books)
    _put(
        client,
        [{"provider": "films", "kind": "movie", "mapping": {}}],
    )

    response = client.post("/api/v1/enrichment/lookup", json={"text": "matrix"})

    assert response.status_code == 200
    [group] = response.json()
    assert (group["provider"], group["kind"], group["type_ids"]) == (
        "films",
        "movie",
        [str(FILM.id)],
    )
    assert [r["title"] for r in group["records"]] == [
        "The Matrix",
        "The Matrix Reloaded",
    ]
    assert all(r["item_ids"] == [] for r in group["records"])
    assert group["failure"] is None
    listed = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()
    assert listed[0]["link"] is None


def test_a_lookup_with_nothing_to_look_for_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Blank text asks no source."""
    client = _sources_client(["films"], films, books)

    response = client.post("/api/v1/enrichment/lookup", json={"text": "   "})

    assert response.status_code == 400
    assert films.calls == 0


def test_a_result_says_where_the_record_lives_at_its_source(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Sources that give an address have it passed on, and others give none."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    found = client.post(
        f"/api/v1/enrichment/items/{ITEM}/search",
        json={"provider": "films", "text": "matrix"},
    ).json()["records"]

    assert [c["record"]["url"] for c in found] == [None, None]


def test_a_lookup_can_name_the_kinds_to_look_in(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A kind no type uses is looked at when named, and no type could take it."""
    client = _sources_client(["films", "books"], films, books)
    _put(client, [{"provider": "films", "kind": "movie", "mapping": {}}])

    response = client.post(
        "/api/v1/enrichment/lookup",
        json={"text": "keanu", "kinds": [{"provider": "films", "kind": "person"}]},
    )

    assert response.status_code == 200
    [group] = response.json()
    assert (group["kind"], group["type_ids"]) == ("person", [])
    assert [r["title"] for r in group["records"]] == ["Keanu Reeves"]


def test_a_lookup_result_carries_the_address_of_its_record(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The address a source gave is passed on with each result of the lookup."""
    films.urls = {"m1": "https://films.example/m1"}
    client = _sources_client(["films"], films, books)
    _put(client, [{"provider": "films", "kind": "movie", "mapping": {}}])

    [group] = client.post("/api/v1/enrichment/lookup", json={"text": "matrix"}).json()

    assert {r["external_id"]: r["url"] for r in group["records"]} == {
        "m1": "https://films.example/m1",
        "m2": None,
    }


def test_a_lookup_naming_too_many_kinds_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """More kinds than the limit are refused at the door."""
    client = _sources_client(["films"], films, books)
    kinds = [{"provider": "films", "kind": f"k{n}"} for n in range(MAX_KINDS + 1)]

    response = client.post(
        "/api/v1/enrichment/lookup", json={"text": "x", "kinds": kinds}
    )

    assert response.status_code == 422


def _source_search(
    client: TestClient, body: dict[str, object], kind: str = "movie"
) -> Response:
    """Search one kind at the films source."""
    return client.post(
        f"/api/v1/enrichment/sources/films/kinds/{kind}/search", json=body
    )


def test_a_sources_records_of_one_kind_are_paged_by_cursor(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Each page carries the cursor of the next, and the last carries none."""
    client = _sources_client(["films"], films, books)

    first = _source_search(client, {"text": "matrix", "limit": 1})

    assert first.status_code == 200
    body = first.json()
    assert [r["external_id"] for r in body["items"]] == ["m1"]
    assert body["items"][0]["item_ids"] == []
    assert body["type_ids"] == []
    assert body["next_cursor"]
    last = _source_search(
        client, {"text": "matrix", "limit": 1, "cursor": body["next_cursor"]}
    ).json()
    assert [r["external_id"] for r in last["items"]] == ["m2"]
    assert last["next_cursor"] is None


def test_paging_a_source_that_is_off_or_a_kind_it_lacks_is_not_found(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Only a turned-on source's own kinds can be paged."""
    client = _sources_client([], films, books)

    assert _source_search(client, {"text": "matrix"}).status_code == 404
    client = _sources_client(["films"], films, books)
    assert _source_search(client, {"text": "matrix"}, kind="nope").status_code == 404


def test_paging_a_source_refuses_blank_text_and_a_bad_cursor(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Blank text and an unreadable cursor are 400; too large a page is 422."""
    client = _sources_client(["films"], films, books)

    assert _source_search(client, {"text": "  "}).status_code == 400
    assert _source_search(client, {"text": "m", "cursor": "nope"}).status_code == 400
    assert _source_search(client, {"text": "m", "limit": 21}).status_code == 422
    assert films.calls == 0


def test_a_record_s_page_carries_its_groups_and_pictures(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The record, its summary, its linked groups and its picture, by POST."""
    films.summaries["m1"] = "A hacker learns the truth."
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"")
    films.related["m1"] = (
        RelatedRecords(
            key="sequels",
            label="Sequels",
            kind="movie",
            records=(Candidate(external_id="m2", title="The Matrix Reloaded"),),
        ),
    )
    client = _sources_client(["films"], films, books)

    response = client.post(
        "/api/v1/enrichment/sources/films/kinds/movie/records/m1/lookup"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["record"]["title"] == "The Matrix"
    assert body["record"]["item_ids"] == []
    assert body["summary"] == "A hacker learns the truth."
    assert body["kind_label"] == "Movies"
    [group] = body["groups"]
    assert (group["key"], group["label"], group["kind"]) == (
        "sequels",
        "Sequels",
        "movie",
    )
    assert group["records"][0]["external_id"] == "m2"
    assert body["pictures"] == [
        {
            "provider": "films",
            "provider_label": "Film database",
            "kind": "movie",
            "external_id": "m1",
            "image_url": "/api/v1/enrichment/sources/films/images/m1",
            "url": None,
        }
    ]


def test_a_record_s_page_at_a_source_that_is_off_is_not_found(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A turned-off source has no pages, and is not asked."""
    client = _sources_client([], films, books)

    response = client.post(
        "/api/v1/enrichment/sources/films/kinds/movie/records/m1/lookup"
    )

    assert response.status_code == 404
    assert films.calls == 0


def test_a_record_s_page_is_not_a_get(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """It asks an outside service, so another site cannot set it off with a link."""
    client = _sources_client(["films"], films, books)

    response = client.get(
        "/api/v1/enrichment/sources/films/kinds/movie/records/m1/lookup"
    )

    assert response.status_code == 405
    assert films.calls == 0


def test_a_record_names_the_items_holding_another_edition_of_it(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Another edition of the same work is listed apart from the items matched."""
    films.identifiers["m2"] = ("olwork:OL1W",)
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    other = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    other.know(["olwork:OL1W"])
    asyncio.run(repos.links.add(other))
    client = _sources_client(["films"], films, books)
    cast("FastAPI", client.app).dependency_overrides[get_enrichment_repos] = lambda: (
        repos
    )

    body = _source_search(client, {"text": "matrix"}).json()

    by_id = {r["external_id"]: r for r in body["items"]}
    assert (by_id["m1"]["item_ids"], by_id["m1"]["edition_item_ids"]) == (
        [str(ITEM)],
        [],
    )
    assert (by_id["m2"]["item_ids"], by_id["m2"]["edition_item_ids"]) == (
        [],
        [str(ITEM)],
    )


def test_an_items_sources_say_when_values_were_applied(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A match alone has no applied time."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    client.put(
        f"/api/v1/enrichment/items/{ITEM}/links/films", json={"external_id": "m1"}
    )

    offered = client.get(f"/api/v1/enrichment/items/{ITEM}/sources").json()

    assert offered[0]["link"]["applied_at"] is None


def test_a_record_is_found_at_the_other_sources_by_shared_id(
    films: InMemoryEnrichmentProvider,
) -> None:
    """One group for each other source that has it, by POST."""
    other = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="books",
            label="Other database",
            kinds=(RecordKind(key="movie", label="Movies"),),
        ),
        {"movie": {"o9": ("Matrix", {})}},
    )
    films.identifiers["m1"] = ("imdb:tt0133093",)
    other.identifiers["o9"] = ("imdb:tt0133093",)
    client = _sources_client(["films", "books"], films, other)
    address = "/api/v1/enrichment/sources/films/kinds/movie/records/m1/elsewhere"

    assert client.get(address).status_code == 405
    assert other.calls == 0
    response = client.post(address)

    assert response.status_code == 200
    [group] = response.json()
    assert (group["provider"], group["provider_label"]) == ("books", "Other database")
    assert [r["external_id"] for r in group["records"]] == ["o9"]
    assert group["failure"] is None


def test_an_items_suggested_matches_are_asked_for_by_post(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """An item with no match yet has nothing to go on, and nothing is asked."""
    client = _sources_client(["films", "books"], films, books)
    address = f"/api/v1/enrichment/items/{ITEM}/suggestions"

    assert client.get(address).status_code == 405
    response = client.post(address)

    assert response.status_code == 200
    assert response.json() == []
    assert (films.calls, books.calls) == (0, 0)


def test_one_review_covers_every_source_of_the_type(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The combined screen's data, and nothing is written."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)

    response = client.post(
        f"/api/v1/enrichment/items/{ITEM}/comparison",
        json={"records": {"films": "m1"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["version"].startswith("2026-11-30T12:00:00")
    assert body["fields"] == {"name": "Name", "year": "Year"}
    assert body["sources"] == [
        {
            "provider": "films",
            "label": "Film database",
            "kind": "movie",
            "status": "read",
            "message": None,
            "external_id": "m1",
            "linked": False,
            "attribution": None,
        }
    ]
    assert body["rows"] == [
        {
            "target": "year",
            "current": None,
            "outcome": "only",
            "offers": [{"provider": "films", "source_field": "year", "value": "1999"}],
            "proposed": "1999",
            "chosen_from": ["films"],
            "status": "new",
            "ticked": True,
            "default_pick": "films",
            "combined": False,
        }
    ]
    assert body["unmapped"] == []


def test_a_combined_review_lists_what_goes_nowhere(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source field with no place says where it could go."""
    nicknamed = InMemoryEnrichmentProvider(
        films.info, {"movie": {"m1": ("The Matrix", {"nickname": "Neo"})}}
    )
    client = _sources_client(["films"], nicknamed, books)
    _set_up_films(client)
    url = f"/api/v1/enrichment/items/{ITEM}/comparison"

    body = client.post(url, json={"records": {"films": "m1"}}).json()
    unmatched = client.post(url, json={}).json()

    assert body["unmapped"] == [
        {
            "provider": "films",
            "source_field": "nickname",
            "value": "Neo",
            "target": None,
            "options": ["name"],
            "new_kinds": ["text", "longtext"],
            "needs_lookup": False,
        }
    ]
    assert unmatched["sources"][0]["status"] == "not_matched"


def test_the_choices_from_a_combined_review_are_applied(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The picked value is written and can be undone."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    base = f"/api/v1/enrichment/items/{ITEM}"
    choice = {"records": {"films": "m1"}}
    review = client.post(f"{base}/comparison", json=choice).json()

    applied = client.post(
        f"{base}/comparison/apply",
        json={
            **choice,
            "version": review["version"],
            "fields": [{"target": "year", "provider": "films"}],
        },
    )
    undone = client.post(f"{base}/undo", json={"undo_id": applied.json()["undo_id"]})

    assert applied.status_code == 200
    assert applied.json()["applied"] == ["year"]
    assert undone.status_code == 200


def _picturing(films: InMemoryEnrichmentProvider) -> InMemoryEnrichmentProvider:
    """The films source, with terms that let its pictures be kept and one picture."""
    provider = InMemoryEnrichmentProvider(
        replace(films.info, pictures_saveable=True),
        {"movie": {"m1": ("The Matrix", {"year": 1999})}},
    )
    provider.images["m1"] = ProviderImage(content_type="image/png", data=b"small")
    provider.large_images["m1"] = ProviderImage(content_type="image/png", data=b"big")
    return provider


def test_a_combined_review_offers_pictures_and_the_apply_keeps_and_undoes_them(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source that allows it offers its picture; undo takes the kept one away."""
    client = _sources_client(["films"], _picturing(films), books)
    pictures = InMemoryItemPictures()
    cast("FastAPI", client.app).dependency_overrides[get_enrichment_item_pictures] = (
        lambda: pictures
    )
    _set_up_films(client)
    base = f"/api/v1/enrichment/items/{ITEM}"
    choice = {"records": {"films": "m1"}}

    review = client.post(f"{base}/comparison", json=choice).json()
    applied = client.post(
        f"{base}/comparison/apply",
        json={
            **choice,
            "version": review["version"],
            "fields": [],
            "pictures": [{"provider": "films", "ref": "m1", "as_cover": True}],
        },
    )
    undone = client.post(f"{base}/undo", json={"undo_id": applied.json()["undo_id"]})

    assert review["pictures"] == [
        {
            "provider": "films",
            "label": "Film database",
            "ref": "m1",
            "image_url": "/api/v1/enrichment/sources/films/images/m1",
            "saved": False,
        }
    ]
    assert review["has_cover"] is False
    assert applied.status_code == 200, applied.text
    assert applied.json()["pictures"] == 1
    assert applied.json()["problems"] == []
    assert [k.as_cover for k in pictures.saved] == [True]
    assert undone.status_code == 200, undone.text
    assert pictures.removed == [pictures.saved[0].file_id]


def test_one_field_a_source_gave_can_be_taken_back_and_the_take_back_undone(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Only that field is cleared, and what is already clear is refused."""
    client = _sources_client(["films"], films, books)
    _set_up_films(client)
    base = f"/api/v1/enrichment/items/{ITEM}"
    choice = {"records": {"films": "m1"}}
    review = client.post(f"{base}/comparison", json=choice).json()
    client.post(
        f"{base}/comparison/apply",
        json={
            **choice,
            "version": review["version"],
            "fields": [{"target": "year", "provider": "films"}],
        },
    )
    url = f"{base}/sources/films/fields"

    taken = client.delete(f"{url}/year")
    again = client.delete(f"{url}/year")
    unmatched = client.delete(f"{base}/sources/books/fields/year")
    name = client.delete(f"{url}/name")
    undone = client.post(f"{base}/undo", json={"undo_id": taken.json()["undo_id"]})

    assert taken.status_code == 200, taken.text
    assert again.status_code == 409
    assert unmatched.status_code == 404
    assert name.status_code == 400
    assert undone.status_code == 200, undone.text


@pytest.mark.parametrize("route", ["comparison", "review"])
def test_a_new_field_is_reviewed_and_applied(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider, route: str
) -> None:
    """It is added to the item with the value."""
    nicknamed = InMemoryEnrichmentProvider(
        films.info, {"movie": {"m1": ("The Matrix", {"nickname": "Neo"})}}
    )
    client = _sources_client(["films"], nicknamed, books)
    _set_up_films(client)
    base = f"/api/v1/enrichment/items/{ITEM}"
    added = [{"key": "alias", "label": "Alias", "kind": "text"}]
    if route == "comparison":
        ask: dict[str, object] = {
            "records": {"films": "m1"},
            "mappings": {"films": {"nickname": "alias"}},
        }
        accepted = {"target": "alias", "provider": "films"}
        apply = f"{base}/comparison/apply"
    else:
        ask = {
            "provider": "films",
            "external_id": "m1",
            "mapping": {"nickname": "alias"},
        }
        accepted = {"source_field": "nickname", "target": "alias"}
        apply = f"{base}/apply"

    review = client.post(f"{base}/{route}", json={**ask, "new_fields": added}).json()
    applied = client.post(
        apply,
        json={
            **ask,
            "new_fields": added,
            "version": review["version"],
            "fields": [accepted],
        },
    )

    assert review["own_fields"] == ["alias"]
    assert applied.status_code == 200, applied.text


def test_a_larger_picture_can_be_asked_for_to_look_at_and_is_not_kept(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """`size=large` gives the source's bigger version, served as the small is."""
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"small")
    films.large_images["m1"] = ProviderImage(content_type="image/jpeg", data=b"large")
    client = _client(["films"], films, books)

    small = client.get("/api/v1/enrichment/sources/films/images/m1")
    large = client.get("/api/v1/enrichment/sources/films/images/m1?size=large")

    assert small.content == b"small"
    assert large.content == b"large"
    assert large.headers["content-type"] == "image/jpeg"
    assert large.headers["cache-control"] == "private, max-age=86400"


def test_a_picture_size_that_is_not_one_of_the_two_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Only small and large exist."""
    films.images["m1"] = ProviderImage(content_type="image/png", data=b"small")

    response = _client(["films"], films, books).get(
        "/api/v1/enrichment/sources/films/images/m1?size=huge"
    )

    assert response.status_code == 422


def test_a_larger_picture_of_a_source_that_is_off_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The same rule as the small one: a source nobody turned on is not asked."""
    films.large_images["m1"] = ProviderImage(content_type="image/jpeg", data=b"large")

    response = _client([], films, books).get(
        "/api/v1/enrichment/sources/films/images/m1?size=large"
    )

    assert response.status_code == 409
    assert films.calls == 0


_TRURO = {"lat": 50.2632, "lon": -5.051, "label": "Truro, Cornwall, England"}
_BORN = {"key": "born_at", "label": "Born at", "kind": "location"}


def _born_somewhere(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> TestClient:
    named = InMemoryEnrichmentProvider(
        films.info,
        {"movie": {"m1": ("The Matrix", {"birth_place": {"label": "Truro"}})}},
    )
    client = _sources_client(["films"], named, books)
    _set_up_films(client)
    return client


def test_a_chosen_place_stands_in_for_a_name_and_is_what_gets_written(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source names a place; the person's match gives it a point."""
    client = _born_somewhere(films, books)
    base = f"/api/v1/enrichment/items/{ITEM}"
    asked = {"provider": "films", "external_id": "m1"}

    before = client.post(f"{base}/review", json=asked).json()
    chosen = {**asked, "places": {"birth_place": _TRURO}, "new_fields": [_BORN]}
    review = client.post(
        f"{base}/review", json={**chosen, "mapping": {"birth_place": "born_at"}}
    ).json()
    applied = client.post(
        f"{base}/apply",
        json={
            **chosen,
            "version": review["version"],
            "fields": [{"source_field": "birth_place", "target": "born_at"}],
        },
    )

    [named] = before["rows"]
    assert named["needs_lookup"] is True
    assert "location" not in named["new_kinds"]
    [row] = review["rows"]
    assert row["needs_lookup"] is False
    assert row["converted"] == {**_TRURO, "source": "lookup"}
    assert applied.status_code == 200
    assert applied.json()["applied"] == ["birth_place"]


def test_a_chosen_place_is_used_across_all_sources(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The combined review takes the choice by source and then by field."""
    client = _born_somewhere(films, books)
    base = f"/api/v1/enrichment/items/{ITEM}"
    asked = {"records": {"films": "m1"}}

    before = client.post(f"{base}/comparison", json=asked).json()
    chosen = {
        **asked,
        "places": {"films": {"birth_place": _TRURO}},
        "new_fields": [_BORN],
        "mappings": {"films": {"birth_place": "born_at"}},
    }
    review = client.post(f"{base}/comparison", json=chosen).json()
    applied = client.post(
        f"{base}/comparison/apply",
        json={
            **chosen,
            "version": review["version"],
            "fields": [{"target": "born_at", "provider": "films"}],
        },
    )

    assert before["unmapped"][0]["needs_lookup"] is True
    [row] = review["rows"]
    assert row["offers"][0]["value"] == {**_TRURO, "source": "lookup"}
    assert applied.json()["applied"] == ["born_at"]
