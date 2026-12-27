from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.choice_list_source import (
    PresetChoiceListSource,
    get_choice_list_source,
)
from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.entrypoints.api.shared.bridges.collection_members import (
    CollectionsMembers,
    get_collection_members,
)
from app.entrypoints.api.shared.bridges.file_undo import MediaFileUndo, get_file_undo
from app.entrypoints.api.shared.bridges.item_companions import (
    ItemCompanionCopier,
    get_item_companions,
)
from app.entrypoints.api.shared.bridges.item_covers import (
    MediaItemCovers,
    get_item_covers,
)
from app.entrypoints.api.shared.bridges.item_dependents import (
    ItemDependentsPurger,
    get_item_dependents,
)
from app.entrypoints.api.shared.bridges.link_undo import (
    EnrichmentLinkUndo,
    get_link_undo,
)
from app.entrypoints.api.shared.bridges.stored_queries import build_command_graph_repos
from app.entrypoints.api.shared.clock import Today, get_today
from app.modules.graph.adapters.persistence.unit_of_work import create_graph_uow
from app.modules.graph.application.aggregate_nodes import AggregateNodes
from app.modules.graph.application.count_edge_type_attribute_usage import (
    CountEdgeTypeAttributeUsage,
)
from app.modules.graph.application.count_node_type_attribute_usage import (
    CountNodeTypeAttributeUsage,
)
from app.modules.graph.application.count_node_types import CountNodeTypes
from app.modules.graph.application.count_nodes import CountNodes
from app.modules.graph.application.create_area import CreateArea
from app.modules.graph.application.create_edge import CreateEdge
from app.modules.graph.application.create_edge_type import CreateEdgeType
from app.modules.graph.application.create_edges import CreateEdges
from app.modules.graph.application.create_node import CreateNode
from app.modules.graph.application.create_node_type import CreateNodeType
from app.modules.graph.application.delete_area import DeleteArea
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.delete_edge_type import DeleteEdgeType
from app.modules.graph.application.delete_node import DeleteNode
from app.modules.graph.application.delete_node_type import DeleteNodeType
from app.modules.graph.application.delete_nodes import DeleteNodes
from app.modules.graph.application.duplicate_node import DuplicateNode
from app.modules.graph.application.get_area import GetArea
from app.modules.graph.application.get_computed_values import GetComputedValues
from app.modules.graph.application.get_edge import GetEdge
from app.modules.graph.application.get_edge_type import GetEdgeType
from app.modules.graph.application.get_item_path import GetItemPath
from app.modules.graph.application.get_node import GetNode
from app.modules.graph.application.get_node_type import GetNodeType
from app.modules.graph.application.list_areas import ListAreas
from app.modules.graph.application.list_attribute_values import ListAttributeValues
from app.modules.graph.application.list_deleted_edges import ListDeletedEdges
from app.modules.graph.application.list_deleted_nodes import ListDeletedNodes
from app.modules.graph.application.list_edge_types import ListEdgeTypes
from app.modules.graph.application.list_edges import ListEdges
from app.modules.graph.application.list_item_contents import ListItemContents
from app.modules.graph.application.list_item_fields import ListItemFields
from app.modules.graph.application.list_node_history import ListNodeHistory
from app.modules.graph.application.list_node_types import ListNodeTypes
from app.modules.graph.application.list_nodes import ListNodes
from app.modules.graph.application.list_shared_subtype_fields import (
    ListSharedSubtypeFields,
)
from app.modules.graph.application.list_subtypes import ListSubtypes
from app.modules.graph.application.list_type_history import ListTypeHistory
from app.modules.graph.application.map_connections import MapConnections
from app.modules.graph.application.map_nodes import MapNodes
from app.modules.graph.application.plan_parent_change import PlanParentChange
from app.modules.graph.application.preview_duplicate import PreviewDuplicate
from app.modules.graph.application.promote_extra_schema_field import (
    PromoteExtraSchemaField,
)
from app.modules.graph.application.promote_subtype_field import PromoteSubtypeField
from app.modules.graph.application.purge_deleted_edge import PurgeDeletedEdge
from app.modules.graph.application.purge_deleted_node import PurgeDeletedNode
from app.modules.graph.application.purge_edge_type_attribute import (
    PurgeEdgeTypeAttribute,
)
from app.modules.graph.application.purge_node_type_attribute import (
    PurgeNodeTypeAttribute,
)
from app.modules.graph.application.random_node import RandomNode
from app.modules.graph.application.rename_area import RenameArea
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.search_edges import SearchEdges
from app.modules.graph.application.search_node_counts import SearchNodeCounts
from app.modules.graph.application.search_nodes import SearchNodes
from app.modules.graph.application.summarise_changes import SummariseChanges
from app.modules.graph.application.tag_nodes import TagNodes
from app.modules.graph.application.timeline import (
    ListTimeline,
    ListTimelineConnections,
    ListTimelineLanes,
    ListUndated,
    SummariseTimeline,
    SummariseTimelineLanes,
)
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_item_change import UndoItemChange
from app.modules.graph.application.undo_run import UndoRun
from app.modules.graph.application.undo_type_change import UndoTypeChange
from app.modules.graph.application.undo_type_deletion import UndoTypeDeletion
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_edge_type import UpdateEdgeType
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.application.update_node_type import UpdateNodeType
from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork
from app.platform.database import get_session_factory
from app.shared_kernel.access_guard import AccessGuard

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def get_graph_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> GraphUnitOfWork:
    """Return a unit of work over the graph tables, for commands."""
    return create_graph_uow(session_factory, build_command_graph_repos)


async def get_graph_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[GraphRepos]:
    """Return a read-only repository bundle over the graph tables, for queries."""
    async with session_factory() as session:
        yield build_search_graph_repos(session)


def get_create_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreateNode:
    return CreateNode(uow, guard, choice_lists)


def get_duplicate_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    companions: Annotated[ItemCompanionCopier, Depends(get_item_companions)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> DuplicateNode:
    return DuplicateNode(uow, guard, companions, choice_lists)


def get_preview_duplicate_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> PreviewDuplicate:
    return PreviewDuplicate(repos, guard, choice_lists)


def get_get_node_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetNode:
    return GetNode(repos, guard)


def get_get_computed_values_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> GetComputedValues:
    return GetComputedValues(repos, guard, today=today)


def get_list_item_contents_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListItemContents:
    return ListItemContents(repos, guard)


def get_get_item_path_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetItemPath:
    return GetItemPath(repos, guard)


def get_list_nodes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    collection_members: Annotated[CollectionsMembers, Depends(get_collection_members)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> ListNodes:
    return ListNodes(
        repos, guard, collection_members, item_covers=item_covers, today=today
    )


def get_random_node_use_case(
    list_nodes: Annotated[ListNodes, Depends(get_list_nodes_use_case)],
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
) -> RandomNode:
    return RandomNode(repos, guard, list_nodes, item_covers=item_covers)


def get_count_nodes_use_case(
    list_nodes: Annotated[ListNodes, Depends(get_list_nodes_use_case)],
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CountNodes:
    return CountNodes(repos, guard, list_nodes)


def get_search_nodes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> SearchNodes:
    return SearchNodes(repos, guard, item_covers=item_covers, today=today)


def get_map_nodes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> MapNodes:
    return MapNodes(repos, guard, item_covers=item_covers, today=today)


def get_list_undated_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> ListUndated:
    return ListUndated(repos, guard, item_covers=item_covers, today=today)


def get_list_timeline_connections_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> ListTimelineConnections:
    return ListTimelineConnections(repos, guard, today=today)


def get_list_timeline_lanes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> ListTimelineLanes:
    return ListTimelineLanes(repos, guard, today=today)


def get_summarise_timeline_lanes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> SummariseTimelineLanes:
    return SummariseTimelineLanes(repos, guard, today=today)


def get_summarise_timeline_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> SummariseTimeline:
    return SummariseTimeline(repos, guard, item_covers=item_covers, today=today)


def get_list_timeline_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> ListTimeline:
    return ListTimeline(repos, guard, item_covers=item_covers, today=today)


def get_map_connections_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_covers: Annotated[MediaItemCovers, Depends(get_item_covers)],
    today: Annotated[Today, Depends(get_today)],
) -> MapConnections:
    return MapConnections(repos, guard, item_covers=item_covers, today=today)


def get_search_node_counts_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> SearchNodeCounts:
    return SearchNodeCounts(repos, guard, today=today)


def get_aggregate_nodes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> AggregateNodes:
    return AggregateNodes(repos, guard, today=today)


def get_count_node_types_use_case(
    list_nodes: Annotated[ListNodes, Depends(get_list_nodes_use_case)],
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CountNodeTypes:
    return CountNodeTypes(repos, guard, list_nodes)


def get_list_item_fields_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListItemFields:
    return ListItemFields(repos, guard)


def get_update_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdateNode:
    return UpdateNode(uow, guard, choice_lists)


def get_entry_undoer(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    update_node: Annotated[UpdateNode, Depends(get_update_node_use_case)],
    update_edge: Annotated[UpdateEdge, Depends(get_update_edge_use_case)],
    files: Annotated[MediaFileUndo, Depends(get_file_undo)],
    links: Annotated[EnrichmentLinkUndo, Depends(get_link_undo)],
) -> EntryUndoer:
    return EntryUndoer(
        uow,
        guard,
        update_node=update_node,
        update_edge=update_edge,
        delete_edge=DeleteEdge(uow, guard),
        restore_node=RestoreNode(uow, guard),
        restore_edge=RestoreEdge(uow, guard),
        restore_node_type=RestoreNodeType(uow, guard),
        restore_edge_type=RestoreEdgeType(uow, guard),
        files=files,
        links=links,
    )


def get_undo_item_change_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    undoer: Annotated[EntryUndoer, Depends(get_entry_undoer)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UndoItemChange:
    return UndoItemChange(uow, guard, undoer)


def get_undo_run_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    undoer: Annotated[EntryUndoer, Depends(get_entry_undoer)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UndoRun:
    return UndoRun(uow, guard, undoer)


def get_delete_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteNode:
    return DeleteNode(uow, guard)


def get_delete_nodes_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteNodes:
    return DeleteNodes(uow, guard)


def get_tag_nodes_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> TagNodes:
    return TagNodes(uow, guard)


def get_list_deleted_nodes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListDeletedNodes:
    return ListDeletedNodes(repos, guard)


def get_undo_type_deletion_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    undo: Annotated[UndoRun, Depends(get_undo_run_use_case)],
) -> UndoTypeDeletion:
    """Provide the undo of a type's deletion."""
    return UndoTypeDeletion(uow, guard, undo)


def get_restore_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RestoreNode:
    return RestoreNode(uow, guard)


def get_purge_deleted_node_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    dependents: Annotated[ItemDependentsPurger, Depends(get_item_dependents)],
) -> PurgeDeletedNode:
    return PurgeDeletedNode(uow, guard, dependents)


def get_promote_extra_schema_field_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PromoteExtraSchemaField:
    return PromoteExtraSchemaField(uow, guard)


def get_create_edge_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> CreateEdge:
    return CreateEdge(uow, guard, choice_lists)


def get_create_edges_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> CreateEdges:
    return CreateEdges(uow, guard, choice_lists)


def get_get_edge_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetEdge:
    return GetEdge(repos, guard)


def get_list_node_history_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListNodeHistory:
    """Provide the item history reader."""
    return ListNodeHistory(repos, guard)


def get_undo_type_change_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    update_node_type: Annotated[UpdateNodeType, Depends(get_update_node_type_use_case)],
    update_edge_type: Annotated[UpdateEdgeType, Depends(get_update_edge_type_use_case)],
) -> UndoTypeChange:
    """Provide the undo of a change to an item type or connection type."""
    return UndoTypeChange(uow, guard, update_node_type, update_edge_type)


def get_list_type_history_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListTypeHistory:
    """Provide the item type and connection type history reader."""
    return ListTypeHistory(repos, guard)


def get_summarise_changes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> SummariseChanges:
    """Provide the reader of what changed since a time."""
    return SummariseChanges(repos, guard)


def get_list_edges_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListEdges:
    return ListEdges(repos, guard)


def get_search_edges_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    today: Annotated[Today, Depends(get_today)],
) -> SearchEdges:
    return SearchEdges(repos, guard, today=today)


def get_update_edge_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> UpdateEdge:
    return UpdateEdge(uow, guard, choice_lists)


def get_list_deleted_edges_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListDeletedEdges:
    return ListDeletedEdges(repos, guard)


def get_restore_edge_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RestoreEdge:
    return RestoreEdge(uow, guard)


def get_purge_deleted_edge_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    dependents: Annotated[ItemDependentsPurger, Depends(get_item_dependents)],
) -> PurgeDeletedEdge:
    return PurgeDeletedEdge(uow, guard, dependents)


def get_delete_edge_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteEdge:
    return DeleteEdge(uow, guard)


def get_create_node_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreateNodeType:
    return CreateNodeType(uow, guard, choice_lists)


def get_get_node_type_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetNodeType:
    return GetNodeType(repos, guard, choice_lists)


def get_list_node_types_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListNodeTypes:
    return ListNodeTypes(repos, guard, choice_lists)


def get_list_subtypes_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListSubtypes:
    return ListSubtypes(repos, guard, choice_lists)


def get_plan_parent_change_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PlanParentChange:
    return PlanParentChange(repos, guard)


def get_list_shared_subtype_fields_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListSharedSubtypeFields:
    return ListSharedSubtypeFields(repos, guard)


def get_promote_subtype_field_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PromoteSubtypeField:
    return PromoteSubtypeField(uow, guard)


def get_update_node_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdateNodeType:
    return UpdateNodeType(uow, guard, choice_lists)


def get_delete_node_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteNodeType:
    return DeleteNodeType(uow, guard)


def get_create_edge_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreateEdgeType:
    return CreateEdgeType(uow, guard, choice_lists)


def get_get_edge_type_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetEdgeType:
    return GetEdgeType(repos, guard, choice_lists)


def get_list_edge_types_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListEdgeTypes:
    return ListEdgeTypes(repos, guard, choice_lists)


def get_update_edge_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdateEdgeType:
    return UpdateEdgeType(uow, guard, choice_lists)


def get_delete_edge_type_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteEdgeType:
    return DeleteEdgeType(uow, guard)


def get_count_node_type_attribute_usage_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CountNodeTypeAttributeUsage:
    return CountNodeTypeAttributeUsage(repos, guard)


def get_purge_node_type_attribute_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PurgeNodeTypeAttribute:
    return PurgeNodeTypeAttribute(uow, guard)


def get_list_attribute_values_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListAttributeValues:
    return ListAttributeValues(repos, guard)


def get_count_edge_type_attribute_usage_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CountEdgeTypeAttributeUsage:
    return CountEdgeTypeAttributeUsage(repos, guard)


def get_purge_edge_type_attribute_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PurgeEdgeTypeAttribute:
    return PurgeEdgeTypeAttribute(uow, guard)


def get_create_area_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreateArea:
    return CreateArea(uow, guard)


def get_delete_area_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteArea:
    return DeleteArea(uow, guard)


def get_rename_area_use_case(
    uow: Annotated[GraphUnitOfWork, Depends(get_graph_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RenameArea:
    return RenameArea(uow, guard)


def get_get_area_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetArea:
    return GetArea(repos, guard)


def get_list_areas_use_case(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListAreas:
    return ListAreas(repos, guard)
