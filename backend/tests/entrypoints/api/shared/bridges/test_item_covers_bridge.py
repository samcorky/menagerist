"""The graph module's view of covers: thumbnail URLs for a page of items."""

import uuid

from app.entrypoints.api.shared.bridges.item_covers import MediaItemCovers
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
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.list_source_pictures import ListSourcePictures
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.modules.graph.ports.item_covers import CoverSize, CoverThumbnail
from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.in_memory_media_attachment_repository import (  # noqa: E501
    InMemoryMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import make_in_memory_repos
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import AttachmentKey, MediaAttachment
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR


async def _pictures(
    links: list[EnrichmentLink] | None = None,
    enabled: list[str] | None = None,
    guard: InMemoryAccessGuard | None = None,
) -> ListSourcePictures:
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    films = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films", label="Films", kinds=(RecordKind(key="movie", label="Films"),)
        ),
        {"movie": {}},
    )
    for link in links or []:
        await repos.links.add(link)
    return ListSourcePictures(
        repos,
        guard or InMemoryAccessGuard(),
        ProviderRegistry([films]),
        InMemoryProviderSettings(enabled or []),
        InMemoryItemTypes(),
    )


async def _cover(
    assets: InMemoryMediaAssetRepository,
    attachments: InMemoryMediaAttachmentRepository,
    node_id: uuid.UUID,
    *,
    thumbnail: bool,
) -> MediaAsset:
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.has_thumbnail = thumbnail
    await assets.add(asset)
    await attachments.add(
        MediaAttachment.for_node(
            asset_id=asset.id, node_id=node_id, attribute_key=AttachmentKey.COVER
        )
    )
    return asset


async def test_gives_the_thumbnail_url_of_each_cover() -> None:
    """An item with a cover maps to where its thumbnail is served."""
    assets = InMemoryMediaAssetRepository()
    attachments = InMemoryMediaAttachmentRepository(assets)
    covers = MediaItemCovers(
        make_in_memory_repos(assets=assets, attachments=attachments),
        InMemoryAccessGuard(),
        await _pictures(),
    )
    node_id = uuid.uuid4()
    asset = await _cover(assets, attachments, node_id, thumbnail=True)

    found = await covers.thumbnails([node_id, uuid.uuid4()], SYSTEM_ACTOR)

    assert found == {node_id: CoverThumbnail(url=f"/api/v1/media/{asset.id}/thumbnail")}


async def test_leaves_covers_out_for_an_actor_who_may_not_read_media() -> None:
    """A list still comes back, without covers, rather than being refused."""
    assets = InMemoryMediaAssetRepository()
    attachments = InMemoryMediaAttachmentRepository(assets)
    covers = MediaItemCovers(
        make_in_memory_repos(assets=assets, attachments=attachments),
        InMemoryAccessGuard(deny=True),
        await _pictures(),
    )
    node_id = uuid.uuid4()
    await _cover(assets, attachments, node_id, thumbnail=True)

    assert await covers.thumbnails([node_id], SYSTEM_ACTOR) == {}


async def test_leaves_source_pictures_out_for_an_actor_who_may_not_read_sources() -> (
    None
):
    """The same for pictures a source offers: left out, not refused."""
    covers = MediaItemCovers(
        make_in_memory_repos(),
        InMemoryAccessGuard(),
        await _pictures(guard=InMemoryAccessGuard(deny=True)),
    )

    assert await covers.source_pictures([uuid.uuid4()], SYSTEM_ACTOR) == {}


async def test_gives_the_larger_thumbnails_with_their_shape() -> None:
    """A cover with larger thumbnails lists each with its size and address."""
    assets = InMemoryMediaAssetRepository()
    attachments = InMemoryMediaAttachmentRepository(assets)
    covers = MediaItemCovers(
        make_in_memory_repos(assets=assets, attachments=attachments),
        InMemoryAccessGuard(),
        await _pictures(),
    )
    node_id = uuid.uuid4()
    asset = await _cover(assets, attachments, node_id, thumbnail=True)
    asset.thumbnail_width, asset.thumbnail_height = 320, 240
    asset.thumbnail_sizes = (640, 1280)

    found = await covers.thumbnails([node_id], SYSTEM_ACTOR)

    assert found[node_id].sizes == (
        CoverSize(
            width=640, height=480, url=f"/api/v1/media/{asset.id}/thumbnail?size=640"
        ),
        CoverSize(
            width=1280, height=960, url=f"/api/v1/media/{asset.id}/thumbnail?size=1280"
        ),
    )


async def test_leaves_out_a_cover_with_no_thumbnail() -> None:
    """Without a thumbnail there is nothing small to show, so the item is left out."""
    assets = InMemoryMediaAssetRepository()
    attachments = InMemoryMediaAttachmentRepository(assets)
    covers = MediaItemCovers(
        make_in_memory_repos(assets=assets, attachments=attachments),
        InMemoryAccessGuard(),
        await _pictures(),
    )
    node_id = uuid.uuid4()
    await _cover(assets, attachments, node_id, thumbnail=False)

    assert await covers.thumbnails([node_id], SYSTEM_ACTOR) == {}


async def test_gives_the_served_address_of_a_source_picture() -> None:
    """The graph is told where to load it from, never the source's own address."""
    node_id = uuid.uuid4()
    link = EnrichmentLink.create(SYSTEM_ACTOR.id, node_id, "films", "movie", "m1", {})
    link.see_picture("poster.jpg")
    covers = MediaItemCovers(
        make_in_memory_repos(),
        InMemoryAccessGuard(),
        await _pictures([link], ["films"]),
    )

    found = await covers.source_pictures([node_id, uuid.uuid4()], SYSTEM_ACTOR)

    assert list(found) == [node_id]
    assert found[node_id].provider == "films"
    assert found[node_id].url == "/api/v1/enrichment/sources/films/images/poster.jpg"
