"""The retention purge composed across graph, collections and media in memory."""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.item_dependents import ItemDependentsPurger
from app.entrypoints.api.shared.bridges.preset_usage import GraphPresetUsage
from app.entrypoints.api.shared.bridges.type_dependents import TypeDependentsPurger
from app.entrypoints.api.shared.purge_deleted import (
    PurgeDeletedContent,
    PurgeDeletedContentCommand,
    PurgeDeletedContentResult,
)
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_membership_repository import (  # noqa: E501
    InMemoryMembershipRepository,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    create_in_memory_collections_uow,
)
from app.modules.collections.application.purge_expired_collections import (
    PurgeExpiredCollections,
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
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.purge_expired_nodes import PurgeExpiredNodes
from app.modules.graph.application.purge_expired_types import PurgeExpiredTypes
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.modules.media.domain.media_attachment import MediaAttachment
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.adapters.persistence.unit_of_work import (
    create_in_memory_preset_uow,
)
from app.modules.presets.application.purge_expired_presets import PurgeExpiredPresets
from app.modules.presets.domain.preset import Preset
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.unit_of_work import (
    create_in_memory_views_uow,
)
from app.modules.views.application.purge_expired_views import PurgeExpiredViews
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.ports.unit_of_work import MediaRepos

ALICE = uuid.UUID(int=101)
BOB = uuid.UUID(int=102)
NOW = datetime.now(UTC)
CUTOFF = NOW - timedelta(days=30)
LONG_AGO = NOW - timedelta(days=31)
MINUTE_AGO = NOW - timedelta(minutes=1)
EVERYONE = ContentFilter.everyone()


class _World:
    """In-memory graph, collections and media wired through the real bridge."""

    def __init__(self) -> None:
        self.graph = build_in_memory_graph_repos()
        self.collections = InMemoryCollectionRepository()
        self.members = InMemoryMembershipRepository(self.collections)
        self.media = make_in_memory_repos()
        self.presets = PresetRepos(presets=InMemoryPresetRepository())
        self.views = ViewsRepos(views=InMemoryViewRepository())
        self.storage = InMemoryMediaStorage()
        self.enrichment = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        collections_repos = CollectionsRepos(
            collections=self.collections, memberships=self.members
        )
        guard = get_access_guard()

        @asynccontextmanager
        async def read() -> AsyncIterator[MediaRepos]:
            yield self.media

        purger = ItemDependentsPurger(
            guard=guard,
            storage=self.storage,
            collections_uow=lambda: create_in_memory_collections_uow(collections_repos),
            media_uow=lambda: create_in_memory_media_uow(self.media),
            enrichment_uow=lambda: create_in_memory_enrichment_uow(self.enrichment),
            media_read=read,
        )
        self.purge = PurgeDeletedContent(
            PurgeExpiredNodes(create_in_memory_graph_uow(self.graph), guard, purger),
            PurgeExpiredCollections(
                create_in_memory_collections_uow(collections_repos), guard
            ),
            PurgeExpiredTypes(
                create_in_memory_graph_uow(self.graph),
                guard,
                TypeDependentsPurger(
                    guard=guard,
                    enrichment_uow=lambda: create_in_memory_enrichment_uow(
                        self.enrichment
                    ),
                ),
            ),
            PurgeExpiredPresets(
                create_in_memory_preset_uow(self.presets),
                guard,
                GraphPresetUsage(self.graph, scope=EVERYONE),
            ),
            PurgeExpiredViews(create_in_memory_views_uow(self.views), guard),
        )

    async def item(
        self, name: str, *, owner: uuid.UUID = ALICE, deleted_at: datetime | None = None
    ) -> Node:
        node = Node.create(owner_id=owner, name=name, type=None)
        node.deleted_at = deleted_at
        await self.graph.nodes.add(node)
        return node

    async def shelf(
        self, name: str, *, owner: uuid.UUID = ALICE, deleted_at: datetime | None = None
    ) -> Collection:
        shelf = Collection.create(name=name, slug=Slug(name), owner_id=owner)
        shelf.deleted_at = deleted_at
        await self.collections.add(shelf)
        return shelf

    async def attach(self, item: Node) -> MediaAsset:
        asset = MediaAsset.create(
            owner_id=item.owner_id or ALICE,
            filename="a.png",
            content_type="image/png",
            size=1,
            sha256="x",
        )
        asset.promote()
        await self.media.assets.add(asset)
        await self.media.attachments.add(
            MediaAttachment.for_node(asset_id=asset.id, node_id=item.id)
        )
        self.storage._files[(asset.id, MediaStatus.ATTACHED.value)] = b"data"
        return asset

    async def link(self, item: Node) -> EnrichmentLink:
        link = EnrichmentLink.create(
            owner_id=item.owner_id or ALICE,
            item_id=item.id,
            provider="open_library",
            kind="book",
            external_id="OL1W",
            fields={},
        )
        await self.enrichment.links.add(link)
        return link

    async def source(self, node_type: NodeType) -> TypeSource:
        source = TypeSource.create(
            owner_id=node_type.owner_id or ALICE,
            type_id=node_type.id,
            provider="open_library",
            kind="book",
            mapping={},
        )
        await self.enrichment.type_sources.replace_for_type(
            node_type.id, [source], owner_id=source.owner_id or ALICE
        )
        return source

    async def run(self, *, dry_run: bool = False) -> PurgeDeletedContentResult:
        return await self.purge.handle(
            PurgeDeletedContentCommand(older_than=CUTOFF, dry_run=dry_run),
            SYSTEM_ACTOR,
        )


async def test_a_full_run_purges_old_content_of_every_owner_and_nothing_else() -> None:
    """Items, their dependents and files, connections and collections go together."""
    w = _World()
    old_a = await w.item("Old A", deleted_at=LONG_AGO)
    old_b = await w.item("Old B", owner=BOB, deleted_at=LONG_AGO)
    recent = await w.item("Recent", deleted_at=MINUTE_AGO)
    live = await w.item("Live")
    own_file = await w.attach(old_a)
    kept_file = await w.attach(live)
    shared = await w.attach(old_b)
    await w.media.attachments.add(
        MediaAttachment.for_node(asset_id=shared.id, node_id=live.id)
    )
    old_shelf = await w.shelf("Old shelf", deleted_at=LONG_AGO)
    recent_shelf = await w.shelf("Recent shelf", deleted_at=MINUTE_AGO)
    live_shelf = await w.shelf("Live shelf")
    for shelf in (old_shelf, recent_shelf, live_shelf):
        for member in (old_a, live):
            await w.members.add(
                Membership(collection_id=shelf.id, item_id=member.id, added_at=NOW)
            )
    on_old = Edge.create(
        owner_id=ALICE, source_id=old_a.id, target_id=live.id, type="knows"
    )
    own = Edge.create(
        owner_id=ALICE, source_id=live.id, target_id=recent.id, type="knows"
    )
    own.deleted_at = LONG_AGO
    for edge in (on_old, own):
        await w.graph.edges.add(edge)

    result = await w.run()

    assert result == PurgeDeletedContentResult(items=2, connections=1, collections=1)
    assert await w.graph.nodes.get_deleted(old_a.id, scope=EVERYONE) is None
    assert await w.graph.nodes.get_deleted(old_b.id, scope=EVERYONE) is None
    assert await w.graph.nodes.get_deleted(recent.id, scope=EVERYONE) is not None
    assert await w.graph.nodes.get(live.id, scope=EVERYONE) is not None
    assert await w.graph.edges.get(on_old.id, scope=EVERYONE) is None
    assert set(w.collections._collections) == {recent_shelf.id, live_shelf.id}
    # Files only the purged items used go; one a live item still uses stays.
    assert await w.media.assets.get(own_file.id, scope=EVERYONE) is None
    assert (own_file.id, MediaStatus.ATTACHED.value) not in w.storage._files
    assert await w.media.assets.get(kept_file.id, scope=EVERYONE) is not None
    assert await w.media.assets.get(shared.id, scope=EVERYONE) is not None
    assert (shared.id, MediaStatus.ATTACHED.value) in w.storage._files
    assert (kept_file.id, MediaStatus.ATTACHED.value) in w.storage._files
    # Memberships of the purged item and collection are gone, live ones stay.
    assert await w.members.collection_ids_for(old_a.id, scope=EVERYONE) == set()
    assert await w.members.collection_ids_for(live.id, scope=EVERYONE) == {
        recent_shelf.id,
        live_shelf.id,
    }


async def test_a_dry_run_reports_the_same_counts_and_changes_nothing() -> None:
    """Counts match the real run; rows, memberships and files stay."""
    w = _World()
    old = await w.item("Old", deleted_at=LONG_AGO)
    asset = await w.attach(old)
    shelf = await w.shelf("Shelf", deleted_at=LONG_AGO)
    await w.members.add(
        Membership(collection_id=shelf.id, item_id=old.id, added_at=NOW)
    )

    dry = await w.run(dry_run=True)

    assert dry == PurgeDeletedContentResult(items=1, connections=0, collections=1)
    assert await w.graph.nodes.get_deleted(old.id, scope=EVERYONE) is not None
    assert shelf.id in w.collections._collections
    assert await w.media.assets.get(asset.id, scope=EVERYONE) is not None
    assert (asset.id, MediaStatus.ATTACHED.value) in w.storage._files
    assert await w.run() == dry


async def test_a_second_run_is_a_no_op() -> None:
    """Nothing is left for a repeat to purge."""
    w = _World()
    await w.item("Old", deleted_at=LONG_AGO)
    await w.shelf("Old shelf", deleted_at=LONG_AGO)
    await w.run()

    assert await w.run() == PurgeDeletedContentResult(
        items=0, connections=0, collections=0
    )


async def test_types_and_presets_follow_the_items_that_carried_them() -> None:
    """An uninstalled pack's types and presets go once their items have."""
    w = _World()
    book_type = NodeType.create(owner_id=ALICE, slug="book", label="Book")
    book_type.deleted_at = LONG_AGO
    await w.graph.node_types.add(book_type)
    link_type = EdgeType.create(owner_id=ALICE, slug="cites", label="Cites")
    link_type.deleted_at = LONG_AGO
    await w.graph.edge_types.add(link_type)
    kept_type = NodeType.create(owner_id=ALICE, slug="film", label="Film")
    kept_type.deleted_at = LONG_AGO
    await w.graph.node_types.add(kept_type)
    preset = Preset.create(
        owner_id=ALICE, kind="choice_list", label="Genres", definition={}
    )
    preset.deleted_at = LONG_AGO
    await w.presets.presets.add(preset)
    # The expired item carries "book" and goes in the same run; a live one keeps "film".
    old = Node.create(owner_id=ALICE, name="Old", type="book")
    old.deleted_at = LONG_AGO
    await w.graph.nodes.add(old)
    await w.graph.nodes.add(Node.create(owner_id=ALICE, name="Live", type="film"))

    result = await w.run()

    assert (result.item_types, result.relationship_types, result.presets) == (1, 1, 1)
    assert await w.graph.node_types.list_deleted_before(NOW, after=None, limit=9) == [
        kept_type
    ]


async def test_enrichment_links_go_with_the_purged_item_and_only_then() -> None:
    """A purged item's links go; a live or recently deleted item keeps its match."""
    w = _World()
    old = await w.item("Old", deleted_at=LONG_AGO)
    recent = await w.item("Recent", deleted_at=MINUTE_AGO)
    live = await w.item("Live")
    for item in (old, recent, live):
        await w.link(item)

    await w.run(dry_run=True)
    assert await w.enrichment.links.list_for_item(old.id, scope=EVERYONE) != []

    await w.run()

    assert await w.enrichment.links.list_for_item(old.id, scope=EVERYONE) == []
    assert await w.enrichment.links.list_for_item(recent.id, scope=EVERYONE) != []
    assert await w.enrichment.links.list_for_item(live.id, scope=EVERYONE) != []


async def test_enrichment_sources_go_with_the_purged_type_and_only_then() -> None:
    """A purged type's sources go; a live or recently deleted type keeps them."""
    w = _World()
    old = NodeType.create(owner_id=ALICE, slug="old", label="Old")
    old.deleted_at = LONG_AGO
    recent = NodeType.create(owner_id=ALICE, slug="recent", label="Recent")
    recent.deleted_at = MINUTE_AGO
    live = NodeType.create(owner_id=ALICE, slug="live", label="Live")
    for node_type in (old, recent, live):
        await w.graph.node_types.add(node_type)
        await w.source(node_type)

    await w.run(dry_run=True)
    assert await w.enrichment.type_sources.list_for_type(old.id, scope=EVERYONE) != []

    await w.run()

    sources = w.enrichment.type_sources
    assert await sources.list_for_type(old.id, scope=EVERYONE) == []
    assert await sources.list_for_type(recent.id, scope=EVERYONE) != []
    assert await sources.list_for_type(live.id, scope=EVERYONE) != []


async def test_an_old_deleted_view_is_purged() -> None:
    """With the rest, and counted on its own."""
    w = _World()
    view = View.create(
        name="Old", slug=Slug("old"), owner_id=ALICE, kind=ViewKind.MAP, setup={}
    )
    view.deleted_at = CUTOFF - timedelta(days=1)
    await w.views.views.add(view)

    assert (await w.run(dry_run=True)).views == 1
    assert (await w.run()).views == 1
    assert await w.views.views.get_deleted(view.id, scope=EVERYONE) is None
