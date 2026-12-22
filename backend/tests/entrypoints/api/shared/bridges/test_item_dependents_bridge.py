import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.item_dependents import ItemDependentsPurger
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_membership_repository import (  # noqa: E501
    InMemoryMembershipRepository,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    create_in_memory_collections_uow,
)
from app.modules.collections.domain.collection import Collection, Membership
from app.modules.collections.ports.unit_of_work import CollectionsRepos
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
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.modules.media.domain.media_attachment import MediaAttachment
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.ports.unit_of_work import MediaRepos

OWNER = uuid.UUID(int=1)


async def _asset(repos: MediaRepos, storage: InMemoryMediaStorage) -> MediaAsset:
    asset = MediaAsset.create(
        owner_id=OWNER, filename="a.png", content_type="image/png", size=1, sha256="x"
    )
    asset.promote()
    await repos.assets.add(asset)
    storage._files[(asset.id, MediaStatus.ATTACHED.value)] = b"data"
    return asset


async def test_purging_an_item_clears_memberships_links_and_its_own_media() -> None:
    """The item leaves every collection and loses its links; shared media stays."""
    media, storage = make_in_memory_repos(), InMemoryMediaStorage()
    collections = InMemoryCollectionRepository()
    members = InMemoryMembershipRepository(collections)
    repos = CollectionsRepos(collections=collections, memberships=members)
    item, other_item = uuid.uuid7(), uuid.uuid7()
    shelf = Collection.create(name="Shelf", slug=Slug("shelf"), owner_id=OWNER)
    await collections.add(shelf)
    for member in (item, other_item):
        await members.add(
            Membership(
                collection_id=shelf.id, item_id=member, added_at=datetime.now(UTC)
            )
        )
    own, shared = await _asset(media, storage), await _asset(media, storage)
    await media.attachments.add(MediaAttachment.for_node(asset_id=own.id, node_id=item))
    await media.attachments.add(
        MediaAttachment.for_node(asset_id=shared.id, node_id=item)
    )
    await media.attachments.add(
        MediaAttachment.for_node(asset_id=shared.id, node_id=other_item)
    )

    enrichment = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    for linked in (item, other_item):
        await enrichment.links.add(
            EnrichmentLink.create(
                owner_id=OWNER,
                item_id=linked,
                provider="open_library",
                kind="book",
                external_id="OL1W",
                fields={},
            )
        )

    @asynccontextmanager
    async def read() -> AsyncIterator[MediaRepos]:
        yield media

    purger = ItemDependentsPurger(
        guard=get_access_guard(),
        storage=storage,
        collections_uow=lambda: create_in_memory_collections_uow(repos),
        media_uow=lambda: create_in_memory_media_uow(media),
        enrichment_uow=lambda: create_in_memory_enrichment_uow(enrichment),
        media_read=read,
    )

    await purger.purge_for_item(item)

    everyone = ContentFilter.everyone()
    assert await members.item_ids(shelf.id, scope=everyone) == {other_item}
    assert await media.assets.get(own.id, scope=everyone) is None
    assert await media.assets.get(shared.id, scope=everyone) is shared
    assert set(storage._files) == {(shared.id, MediaStatus.ATTACHED.value)}
    assert await enrichment.links.list_for_item(item, scope=everyone) == []
    assert await enrichment.links.list_for_item(other_item, scope=everyone) != []
    assert (
        await media.attachments.list_for_target(
            MediaAttachment.for_node(asset_id=own.id, node_id=item).target_type,
            item,
            scope=everyone,
        )
        == []
    )


async def test_purging_connections_deletes_their_own_media_only() -> None:
    """A connection's files go; a picture another connection also uses stays."""
    media, storage = make_in_memory_repos(), InMemoryMediaStorage()
    edge, other_edge, item = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    own, shared, on_item = (
        await _asset(media, storage),
        await _asset(media, storage),
        await _asset(media, storage),
    )
    for asset, target in ((own, edge), (shared, edge), (shared, other_edge)):
        await media.attachments.add(
            MediaAttachment.for_edge(asset_id=asset.id, edge_id=target)
        )
    await media.attachments.add(
        MediaAttachment.for_node(asset_id=on_item.id, node_id=item)
    )

    @asynccontextmanager
    async def read() -> AsyncIterator[MediaRepos]:
        yield media

    purger = ItemDependentsPurger(
        guard=get_access_guard(),
        storage=storage,
        collections_uow=lambda: create_in_memory_collections_uow(
            CollectionsRepos(
                collections=InMemoryCollectionRepository(),
                memberships=InMemoryMembershipRepository(
                    InMemoryCollectionRepository()
                ),
            )
        ),
        media_uow=lambda: create_in_memory_media_uow(media),
        enrichment_uow=lambda: create_in_memory_enrichment_uow(
            EnrichmentRepos(
                links=InMemoryEnrichmentLinkRepository(),
                type_sources=InMemoryTypeSourceRepository(),
                runs=InMemoryEnrichmentRunRepository(),
                rejections=InMemoryRejectedMatchRepository(),
                findings=InMemoryCollectionFindingRepository(),
            )
        ),
        media_read=read,
    )

    await purger.purge_for_edges([edge])

    everyone = ContentFilter.everyone()
    assert await media.assets.get(own.id, scope=everyone) is None
    assert await media.assets.get(shared.id, scope=everyone) is shared
    assert await media.assets.get(on_item.id, scope=everyone) is on_item
    assert set(storage._files) == {
        (shared.id, MediaStatus.ATTACHED.value),
        (on_item.id, MediaStatus.ATTACHED.value),
    }
