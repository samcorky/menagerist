"""Pins which permission every permissioned use case requires."""

import importlib
import inspect
import pkgutil
from typing import Any

import pytest

import app.modules
from app.entrypoints.api.shared.authorisation import (
    ADMIN_ONLY_ACTIONS,
    MEMBER_PERMISSIONS,
)
from app.entrypoints.api.shared.permissions import ALL_PERMISSIONS
from app.shared_kernel.access import Content, Requires
from app.shared_kernel.cqrs import UseCase

EXPECTED_PERMISSIONS: dict[str, str] = {
    "scheduling.GetJobRun": "scheduling:job:read",
    "backup.CreateBackup": "backup:archive:create",
    "backup.DeleteBackup": "backup:archive:delete",
    "backup.DeleteUserExport": "backup:own_data:export",
    "backup.ExportUserData": "backup:own_data:export",
    "backup.ImportUserArchive": "backup:own_data:import",
    "backup.ImportUserData": "backup:own_data:import",
    "backup.ListBackups": "backup:archive:read",
    "backup.OpenBackup": "backup:archive:read",
    "backup.ListUserExports": "backup:own_data:export",
    "backup.OpenUserExport": "backup:own_data:export",
    "backup.PruneBackups": "backup:archive:delete",
    "backup.PruneUserExports": "backup:archive:delete",
    "backup.RestoreBackup": "backup:archive:restore",
    "backup.UploadBackup": "backup:archive:create",
    "backup.VerifyBackup": "backup:archive:read",
    "collections.AddItemsToCollection": "collections:collection:write",
    "collections.CopyItemMemberships": "collections:collection:write",
    "collections.CountCollectionItems": "collections:collection:read",
    "collections.CreateCollection": "collections:collection:write",
    "collections.DeleteCollection": "collections:collection:write",
    "collections.GetCollection": "collections:collection:read",
    "collections.ListCollectionHistory": "collections:collection:read",
    "collections.ListCollections": "collections:collection:read",
    "collections.ListDeletedCollections": "collections:collection:read",
    "collections.PurgeDeletedCollection": "collections:collection:purge",
    "collections.RestoreCollection": "collections:collection:write",
    "collections.RemoveItemFromCollection": "collections:collection:write",
    "collections.RemoveItemsFromCollection": "collections:collection:write",
    "collections.ResolveCollection": "collections:collection:read",
    "collections.UpdateCollection": "collections:collection:write",
    "collections.UndoCollectionChange": "collections:collection:write",
    "catalogue.InstallCatalogueEntry": "catalogue:entry:install",
    "catalogue.ListCatalogueEntries": "catalogue:entry:read",
    "catalogue.PlanCatalogueEntryInstall": "catalogue:entry:install",
    "enrichment.ApplyReview": "enrichment:source:write",
    "enrichment.ClearSourceCache": "enrichment:cache:clear",
    "enrichment.GetCandidateImage": "enrichment:source:read",
    "enrichment.GetTypeSources": "enrichment:source:read",
    "enrichment.LinkItem": "enrichment:source:write",
    "enrichment.ListEnrichmentProviders": "enrichment:provider:read",
    "enrichment.ListSourceCredits": "enrichment:provider:read",
    "enrichment.ListItemSources": "enrichment:source:read",
    "enrichment.ListSourcePictures": "enrichment:source:read",
    "enrichment.RefreshSourcePictures": "enrichment:source:write",
    "enrichment.ReviewItem": "enrichment:source:read",
    "enrichment.ReviewAllSources": "enrichment:source:read",
    "enrichment.ApplyAllSources": "enrichment:source:write",
    "enrichment.ListSourceRecords": "enrichment:source:read",
    "enrichment.LookUpSourceRecord": "enrichment:source:read",
    "enrichment.FindElsewhere": "enrichment:source:read",
    "enrichment.SuggestItemMatches": "enrichment:source:read",
    "enrichment.AutoLinkItem": "enrichment:source:write",
    "enrichment.EnrichNow": "enrichment:source:write",
    "enrichment.StartEnrichmentRun": "enrichment:source:write",
    "enrichment.GetEnrichmentRun": "enrichment:source:read",
    "enrichment.ListEnrichmentRuns": "enrichment:source:read",
    "enrichment.PauseEnrichmentRun": "enrichment:source:write",
    "enrichment.ResumeEnrichmentRun": "enrichment:source:write",
    "enrichment.CancelEnrichmentRun": "enrichment:source:write",
    "enrichment.DismissRunItem": "enrichment:source:write",
    "enrichment.UndoEnrichmentRun": "enrichment:source:write",
    "enrichment.ApplyRunFills": "enrichment:source:write",
    "enrichment.LookUpRecords": "enrichment:source:read",
    "enrichment.SearchCandidates": "enrichment:source:read",
    "enrichment.SetTypeSources": "enrichment:source:write",
    "enrichment.TakeBackField": "enrichment:source:write",
    "enrichment.SaveSourcePicture": "enrichment:source:write",
    "enrichment.UndoLinkChange": "enrichment:source:write",
    "enrichment.UnlinkItem": "enrichment:source:write",
    "enrichment.RejectMatch": "enrichment:source:write",
    "enrichment.FindPossibleMatches": "enrichment:source:read",
    "enrichment.RestoreMatch": "enrichment:source:write",
    "enrichment.ListRejectedMatches": "enrichment:source:read",
    "enrichment.ScanItemForGaps": "enrichment:source:write",
    "enrichment.StartCollectionScan": "enrichment:source:write",
    "enrichment.ListCollectionFindings": "enrichment:source:read",
    "enrichment.DismissCollectionFinding": "enrichment:source:write",
    "enrichment.RestoreCollectionFinding": "enrichment:source:write",
    "examples.InstallExamplePack": "examples:pack:install",
    "examples.ListExampleEntities": "examples:pack:read",
    "examples.ListExamplePacks": "examples:pack:read",
    "examples.PlanExamplePackInstall": "examples:pack:install",
    "examples.UninstallExamplePack": "examples:pack:install",
    "graph.CountEdgeTypeAttributeUsage": "graph:item:read",
    "graph.CountNodeTypeAttributeUsage": "graph:item:read",
    "graph.CreateArea": "graph:item:write",
    "graph.CreateEdge": "graph:item:write",
    "graph.CreateEdgeType": "graph:type:write",
    "graph.CreateEdges": "graph:item:write",
    "graph.CreateNode": "graph:item:write",
    "graph.CreateNodeType": "graph:type:write",
    "graph.DeleteArea": "graph:item:write",
    "graph.RenameArea": "graph:item:write",
    "graph.DeleteEdge": "graph:item:write",
    "graph.DeleteEdgeType": "graph:edge_type:delete",
    "graph.DeleteNode": "graph:item:write",
    "graph.DeleteNodes": "graph:item:write",
    "graph.TagNodes": "graph:item:write",
    "graph.DuplicateNode": "graph:item:write",
    "graph.PreviewDuplicate": "graph:item:read",
    "graph.DeleteNodeType": "graph:node_type:delete",
    "graph.DeleteUnusedNodeType": "graph:node_type:delete",
    "graph.GetArea": "graph:item:read",
    "graph.GetEdge": "graph:item:read",
    "graph.GetEdgeType": "graph:type:read",
    "graph.GetItemPath": "graph:item:read",
    "graph.GetComputedValues": "graph:item:read",
    "graph.GetNode": "graph:item:read",
    "graph.GetNodeType": "graph:type:read",
    "graph.ListAttributeValues": "graph:item:read",
    "graph.ListEdgeTypes": "graph:type:read",
    "graph.ListAreas": "graph:item:read",
    "graph.ListEdges": "graph:item:read",
    "graph.ListNodeHistory": "graph:item:read",
    "graph.ListTypeHistory": "graph:type:read",
    "graph.SummariseChanges": "graph:item:read",
    "graph.ListDeletedEdges": "graph:item:read",
    "graph.ListDeletedNodes": "graph:item:read",
    "graph.PurgeDeletedEdge": "graph:item:purge",
    "graph.RestoreEdge": "graph:item:write",
    "graph.ListItemContents": "graph:item:read",
    "graph.ListItemFields": "graph:item:read",
    "graph.ListNodeTypes": "graph:type:read",
    "graph.ListSubtypes": "graph:type:read",
    "graph.PlanParentChange": "graph:type:write",
    "graph.PromoteSubtypeField": "graph:type:write",
    "graph.ListSharedSubtypeFields": "graph:type:read",
    "graph.CountNodeTypes": "graph:item:read",
    "graph.CountNodes": "graph:item:read",
    "graph.RandomNode": "graph:item:read",
    "graph.ListNodes": "graph:item:read",
    "graph.PromoteExtraSchemaField": "graph:type:write",
    "graph.PurgeDeletedNode": "graph:item:purge",
    "graph.PurgeEdgeTypeAttribute": "graph:edge_type:purge_attribute",
    "graph.PurgeNodeTypeAttribute": "graph:node_type:purge_attribute",
    "graph.AggregateNodes": "graph:item:read",
    "graph.SearchNodeCounts": "graph:item:read",
    "graph.MapNodes": "graph:item:read",
    "graph.SearchNodes": "graph:item:read",
    "graph.ListMatchingItemIds": "graph:item:read",
    "graph.SearchEdges": "graph:item:read",
    "graph.RestoreNode": "graph:item:write",
    "graph.UpdateEdge": "graph:item:write",
    "graph.UpdateEdgeType": "graph:type:write",
    "graph.UndoItemChange": "graph:item:write",
    "graph.UndoRun": "graph:item:write",
    "graph.UpdateNode": "graph:item:write",
    "graph.RestoreEdgeType": "graph:edge_type:delete",
    "graph.RestoreNodeType": "graph:node_type:delete",
    "graph.UndoTypeChange": "graph:type:write",
    "graph.UndoTypeDeletion": "graph:type:write",
    "graph.UpdateNodeType": "graph:type:write",
    "graph.ValidateQuery": "graph:type:read",
    "identity.ClearUserAvatar": "identity:user:update",
    "identity.CreateUser": "identity:user:create",
    "identity.GetUserAvatar": "identity:picture:read",
    "identity.ListSessions": "identity:session:list",
    "identity.ListUsers": "identity:user:list",
    "identity.RenameDevice": "identity:session:revoke",
    "identity.ResetPassword": "identity:user:reset_password",
    "identity.RevokeSession": "identity:session:revoke",
    "identity.UnlockUser": "identity:user:unlock",
    "identity.UpdateUser": "identity:user:update",
    "media.AttachMedia": "media:item:write",
    "media.CopyItemMedia": "media:item:write",
    "media.ClearMediaCover": "media:item:write",
    "media.DeleteMedia": "media:item:write",
    "media.DetachMedia": "media:item:write",
    "media.GetMedia": "media:item:read",
    "media.GetMediaLocation": "media:item:read",
    "media.ListNodeCovers": "media:item:read",
    "media.ListNodeMedia": "media:item:read",
    "media.OrphanMedia": "media:item:write",
    "media.PromoteMedia": "media:item:write",
    "media.RemoveMediaLocation": "media:item:write",
    "media.SetMediaCover": "media:item:write",
    "media.SetMediaSet": "media:item:write",
    "media.StageMedia": "media:item:write",
    "media.UndoMediaChange": "media:item:write",
    "media.UpdateMedia": "media:item:write",
    "media.UploadAndAttachMedia": "media:item:write",
    "presets.CreatePreset": "presets:preset:write",
    "presets.DeletePreset": "presets:preset:write",
    "presets.ExportPresets": "presets:preset:read",
    "presets.GetPreset": "presets:preset:read",
    "presets.ImportPresets": "presets:preset:write",
    "presets.ListPresets": "presets:preset:read",
    "presets.ListPresetHistory": "presets:preset:read",
    "presets.MatchPresets": "presets:preset:read",
    "presets.UpdatePreset": "presets:preset:write",
    "presets.UndoPresetChange": "presets:preset:write",
    "scheduling.RunJobNow": "scheduling:job:run",
    "scheduling.ListJobs": "scheduling:job:read",
    "scheduling.PreviewSchedule": "scheduling:job:read",
    "scheduling.GetJobHistory": "scheduling:job:read",
    "settings.GetSettingsSchema": "settings:instance:read",
    "settings.ListSettings": "settings:instance:read",
    "settings.ListSettingsHistory": "settings:instance:read",
    "settings.ResetSetting": "settings:instance:write",
    "settings.UpdateSettings": "settings:instance:write",
    "system.GetHealthReadyDetail": "system:diagnostics:read",
    "system.GetVersionDetail": "system:diagnostics:read",
    "system.RunBrowserCheck": "system:diagnostics:read",
    "system.CheckForUpdates": "system:release:check",
    "system.GetMetrics": "system:metrics:read",
    "transfer.ExportBundle": "transfer:bundle:read",
    "transfer.GetCollectionExportOptions": "transfer:bundle:read",
    "transfer.ImportBundle": "transfer:bundle:import",
    "transfer.DeleteItemImport": "transfer:bundle:import",
    "transfer.GetItemImport": "transfer:bundle:import",
    "transfer.ImportItems": "transfer:bundle:import",
    "transfer.ImportStoredBundle": "transfer:bundle:import",
    "transfer.InspectStoredItemImport": "transfer:bundle:import",
    "transfer.ListItemImports": "transfer:bundle:import",
    "transfer.InspectItemImport": "transfer:bundle:import",
    "transfer.PlanBundleImport": "transfer:bundle:import",
    "transfer.PlanItemImport": "transfer:bundle:import",
    "transfer.PlanStoredBundle": "transfer:bundle:import",
    "transfer.PlanStoredBundleImport": "transfer:bundle:import",
    "transfer.PlanStoredItemImport": "transfer:bundle:import",
    "transfer.QueueItemImport": "transfer:bundle:import",
    "transfer.UploadItemImport": "transfer:bundle:import",
}

# Permissions are never renamed: a grant stored under a name must keep meaning
# the same thing. A permission is only ever split, with the old one implying the
# new ones through `implied()`.
EXPECTED_CATALOGUE: frozenset[str] = frozenset(
    {
        "backup:archive:create",
        "backup:archive:delete",
        "backup:archive:read",
        "backup:archive:restore",
        "backup:own_data:export",
        "backup:own_data:import",
        "catalogue:entry:install",
        "catalogue:entry:read",
        "collections:collection:purge",
        "collections:collection:read",
        "collections:collection:write",
        "enrichment:cache:clear",
        "enrichment:provider:read",
        "enrichment:source:read",
        "enrichment:source:write",
        "examples:pack:install",
        "examples:pack:read",
        "graph:edge_type:delete",
        "graph:edge_type:purge_attribute",
        "graph:item:purge",
        "graph:item:read",
        "graph:item:write",
        "graph:node_type:delete",
        "graph:node_type:purge_attribute",
        "graph:type:read",
        "graph:type:write",
        "identity:picture:read",
        "identity:session:list",
        "identity:session:revoke",
        "identity:user:create",
        "identity:user:list",
        "identity:user:reset_password",
        "identity:user:unlock",
        "identity:user:update",
        "media:item:read",
        "media:item:write",
        "presets:preset:read",
        "presets:preset:write",
        "scheduling:job:read",
        "scheduling:job:run",
        "settings:instance:read",
        "settings:instance:write",
        "system:diagnostics:read",
        "system:metrics:read",
        "system:release:check",
        "transfer:bundle:import",
        "transfer:bundle:read",
    }
)


def _permissioned() -> dict[str, str]:
    live: dict[str, str] = {}
    for info in pkgutil.walk_packages(app.modules.__path__, "app.modules."):
        if ".application" not in info.name:
            continue
        module = importlib.import_module(info.name)
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if (
                cls.__module__ != module.__name__
                or not issubclass(cls, UseCase)
                or inspect.isabstract(cls)
            ):
                continue
            access: Any = getattr(cls, "access", None)
            if isinstance(access, Content | Requires):
                live[f"{cls.__module__.split('.')[2]}.{cls.__name__}"] = (
                    access.permission.value
                )
    return live


def test_every_use_case_permission_is_pinned() -> None:
    """Changing who may call a use case means editing the pin."""
    assert _permissioned() == EXPECTED_PERMISSIONS


@pytest.mark.parametrize("name", sorted(EXPECTED_PERMISSIONS))
def test_every_non_admin_permission_is_a_member_permission(name: str) -> None:
    """Members lose nothing: every non-admin permission is in the member grant."""
    value = EXPECTED_PERMISSIONS[name]
    admin = {p.value for p in ADMIN_ONLY_ACTIONS}
    member = {p.value for p in MEMBER_PERMISSIONS}
    assert value in admin or value in member


def test_catalogue_is_pinned() -> None:
    """The permission catalogue (19 admin-only, 27 member) changes deliberately."""
    assert {p.value for p in ALL_PERMISSIONS} == EXPECTED_CATALOGUE
    assert len(EXPECTED_CATALOGUE) == 47
