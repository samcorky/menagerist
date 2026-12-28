"""An applied review is undone from the item's history, over the real bridges."""

import uuid
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.bridges.enrichment_item_fields import GraphItemFields
from app.entrypoints.api.shared.bridges.link_history import GraphLinkHistory
from app.entrypoints.api.shared.bridges.link_undo import EnrichmentLinkUndo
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
from app.modules.enrichment.application.apply_all_sources import (
    AcceptedValue,
    ApplyAllSources,
    ApplyAllSourcesCommand,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.application.undo_link_change import UndoLinkChange
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_run import UndoRun, UndoRunCommand
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.domain.node import Node
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from datetime import datetime

    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.domain.review import ItemSnapshot

ME = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
INFO = ProviderInfo(
    key="films", label="Film database", kinds=(RecordKind(key="movie", label="Movies"),)
)


class _World:
    """An item in the graph, a source that knows it, and the undo over both."""

    def __init__(self) -> None:
        self.graph = build_in_memory_graph_repos()
        graph_uow = create_in_memory_graph_uow(self.graph)
        update = UpdateNode(graph_uow, GUARD)
        self.items = GraphItemFields(self.graph, update)
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=GraphLinkHistory(self.graph),
        )
        self.uow = create_in_memory_enrichment_uow(self.repos)
        self.item_types = InMemoryItemTypes()
        self.item_types.add_type(ME.id, FILM)
        self.node = Node.create(owner_id=ME.id, name="Matrix")
        self.undo = UndoRun(
            graph_uow,
            GUARD,
            EntryUndoer(
                graph_uow,
                GUARD,
                update_node=update,
                update_edge=UpdateEdge(graph_uow, GUARD),
                delete_edge=DeleteEdge(graph_uow, GUARD),
                restore_node=RestoreNode(graph_uow, GUARD),
                restore_edge=RestoreEdge(graph_uow, GUARD),
                restore_node_type=RestoreNodeType(graph_uow, GUARD),
                restore_edge_type=RestoreEdgeType(graph_uow, GUARD),
                links=EnrichmentLinkUndo(
                    UndoLinkChange(self.uow, GUARD, self.item_types)
                ),
            ),
        )

    async def set_up(self) -> None:
        await self.graph.nodes.add(self.node)
        self.item_types.add_item(ME.id, self.node.id, ItemType(type=FILM))
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ME.id, FILM.id, "films", "movie", {})],
            owner_id=ME.id,
        )

    async def apply(self, version: datetime) -> uuid.UUID:
        provider = InMemoryEnrichmentProvider(
            INFO, {"movie": {"m1": ("The Matrix", {"title": "The Matrix"})}}
        )
        registry = ProviderRegistry([provider])
        settings = InMemoryProviderSettings(["films"])
        pictures = InMemoryItemPictures()
        result = await ApplyAllSources(
            self.uow,
            GUARD,
            registry,
            settings,
            self.item_types,
            self.items,
            pictures,
            SaveSourcePicture(GUARD, registry, settings, pictures, self.item_types),
        ).handle(
            ApplyAllSourcesCommand(
                item_id=self.node.id,
                version=version,
                fields=[AcceptedValue(target="name", provider="films")],
                providers=("films",),
                records={"films": "m1"},
                mappings={"films": {"title": "name"}},
            ),
            ME,
        )
        assert result.group_id is not None
        return result.group_id

    async def snapshot(self) -> ItemSnapshot:
        found = await self.items.get(self.node.id, scope=ContentFilter.of(ME.id))
        assert found is not None
        return found

    async def link(self) -> EnrichmentLink | None:
        return await self.repos.links.get_for_item(
            self.node.id, "films", scope=ContentFilter.of(ME.id)
        )


async def test_an_applied_review_is_put_back_by_its_group() -> None:
    """The name goes back and the match the review made is removed."""
    world = _World()
    await world.set_up()
    before = await world.snapshot()

    group = await world.apply(before.version)
    assert (await world.snapshot()).name == "The Matrix"
    assert await world.link() is not None

    await world.undo.handle(UndoRunCommand(run_id=group), ME)

    assert (await world.snapshot()).name == "Matrix"
    assert await world.link() is None
