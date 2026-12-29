"""POST /enrichment/items/{id}/pictures keeps a source's picture as the item's own."""

import uuid
from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.enrichment_item_pictures import (
    get_enrichment_item_pictures,
)
from app.entrypoints.api.shared.bridges.enrichment_item_types import (
    get_enrichment_item_types,
)
from app.entrypoints.api.shared.bridges.enrichment_kept_pictures import (
    get_enrichment_kept_pictures,
)
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_provider_registry,
    get_provider_settings,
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
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.provider import (
    ProviderImage,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.ports.item_types import ItemType
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from app.modules.enrichment.ports.item_pictures import SavedPicture

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
ITEM = uuid.UUID(int=0x10)
FILE = uuid.UUID(int=0xF1)


class _Pictures:
    def __init__(self) -> None:
        self.saved: list[tuple[uuid.UUID, SavedPicture, str | None, bool]] = []

    async def save(
        self,
        actor: Actor,
        item_id: uuid.UUID,
        picture: SavedPicture,
        *,
        field_key: str | None,
        as_cover: bool,
        group_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        self.saved.append((item_id, picture, field_key, as_cover))
        return FILE


def _client(*, saveable: bool, pictures: _Pictures) -> TestClient:
    provider = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films",
            label="Film database",
            kinds=(RecordKind(key="movie", label="Films"),),
            pictures_saveable=saveable,
        ),
        {"movie": {"m1": ("Back to the Future", {})}},
    )
    provider.large_images["poster"] = ProviderImage(
        content_type="image/jpeg", data=b"large"
    )
    app = create_app()
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry(
        [provider]
    )
    app.dependency_overrides[get_provider_settings] = lambda: InMemoryProviderSettings(
        ["films"]
    )
    app.dependency_overrides[get_current_actor] = lambda: ALICE
    app.dependency_overrides[get_enrichment_item_pictures] = lambda: pictures
    items = InMemoryItemTypes()
    items.add_item(ALICE.id, ITEM, ItemType(type=None))
    app.dependency_overrides[get_enrichment_item_types] = lambda: items
    return TestClient(app)


def test_a_picture_is_saved_to_the_item_and_the_new_file_is_named() -> None:
    """The reply says which file was made; the picture goes in as asked."""
    pictures = _Pictures()

    response = _client(saveable=True, pictures=pictures).post(
        f"/api/v1/enrichment/items/{ITEM}/pictures",
        json={
            "provider": "films",
            "ref": "poster",
            "field_key": "box",
            "as_cover": True,
        },
    )

    assert response.status_code == 201, response.text
    assert response.json() == {"asset_id": str(FILE)}
    [(item_id, picture, field_key, as_cover)] = pictures.saved
    assert (item_id, field_key, as_cover) == (ITEM, "box", True)
    assert picture.data == b"large"
    assert picture.filename == "Film database poster.jpg"


def test_the_set_and_cover_are_optional() -> None:
    """Without them the picture goes in the default set, not as the cover."""
    pictures = _Pictures()

    response = _client(saveable=True, pictures=pictures).post(
        f"/api/v1/enrichment/items/{ITEM}/pictures",
        json={"provider": "films", "ref": "poster"},
    )

    assert response.status_code == 201
    assert pictures.saved[0][2:] == (None, False)


def test_a_picture_is_kept_when_its_source_does_not_save_them_itself() -> None:
    """Keeping one is the person's choice; the app warns them first."""
    pictures = _Pictures()

    response = _client(saveable=False, pictures=pictures).post(
        f"/api/v1/enrichment/items/{ITEM}/pictures",
        json={"provider": "films", "ref": "poster"},
    )

    assert response.status_code == 201
    assert len(pictures.saved) == 1


def test_a_picture_the_source_lacks_is_not_found() -> None:
    """A missing picture is a 404, and nothing is kept."""
    pictures = _Pictures()

    response = _client(saveable=True, pictures=pictures).post(
        f"/api/v1/enrichment/items/{ITEM}/pictures",
        json={"provider": "films", "ref": "gone"},
    )

    assert response.status_code == 404
    assert pictures.saved == []


class _Kept:
    def __init__(self, *keys: str) -> None:
        self._keys = frozenset(keys)

    async def providers(self) -> frozenset[str]:
        return self._keys


def _credits_client(enabled: list[str], kept: _Kept) -> TestClient:
    films = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films",
            label="Film database",
            kinds=(RecordKind(key="movie", label="Films"),),
            attribution="Film data from the Film database.",
            website="https://films.example",
        ),
        {"movie": {}},
    )
    app = create_app()
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry([films])
    app.dependency_overrides[get_provider_settings] = lambda: InMemoryProviderSettings(
        enabled
    )
    app.dependency_overrides[get_current_actor] = lambda: ALICE
    app.dependency_overrides[get_enrichment_kept_pictures] = lambda: kept
    return TestClient(app)


def test_a_source_that_is_off_is_listed_for_credit_while_files_kept_from_it_exist() -> (
    None
):
    """The credits list says which sources are owed one, and which are turned off."""
    on = _credits_client(["films"], _Kept()).get("/api/v1/enrichment/credits")
    off = _credits_client([], _Kept("films")).get("/api/v1/enrichment/credits")
    nothing = _credits_client([], _Kept()).get("/api/v1/enrichment/credits")

    assert on.status_code == 200
    assert on.json() == [
        {
            "key": "films",
            "label": "Film database",
            "attribution": "Film data from the Film database.",
            "website": "https://films.example",
            "turned_off": False,
        }
    ]
    assert off.json()[0]["turned_off"] is True
    assert nothing.json() == []


def test_refreshing_an_items_pictures_fills_in_a_match_that_has_none() -> None:
    """The route answers quietly, and the link now names the record's picture."""
    from app.modules.enrichment.adapters.api.dependencies import get_enrichment_uow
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
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos

    client = _client(saveable=True, pictures=_Pictures())
    provider = client.app.dependency_overrides[get_provider_registry]().get("films")  # type: ignore[attr-defined]
    provider.images["m1"] = ProviderImage(content_type="image/jpeg", data=b"x")
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    import asyncio

    asyncio.run(repos.links.add(link))
    client.app.dependency_overrides[get_enrichment_uow] = (  # type: ignore[attr-defined]
        lambda: create_in_memory_enrichment_uow(repos)
    )

    response = client.post(f"/api/v1/enrichment/items/{ITEM}/links/refresh", json={})

    assert response.status_code == 200, response.text
    assert response.json() == {"pictures": 1, "read": ["films"], "failed": []}
    assert link.image == "m1"
