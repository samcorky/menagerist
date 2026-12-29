from functools import lru_cache
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.entrypoints.api.shared.bridges.transfer_media import (
    MediaPackSource,
    get_media_pack_source,
)
from app.entrypoints.api.shared.bridges.transfer_places import get_place_lookup
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    PresetPackTarget,
    get_collection_pack_target,
    get_graph_pack_target,
    get_preset_pack_target,
)
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.adapters.persistence.unit_of_work import (
    build_transfer_repos,
    create_transfer_uow,
)
from app.modules.transfer.adapters.storage.bundle_archives import LocalBundleArchives
from app.modules.transfer.adapters.storage.local_import_files import import_file_store
from app.modules.transfer.adapters.storage.table_archives import LocalTableArchives
from app.modules.transfer.adapters.storage.zip_archive_writer import ZipArchiveWriter
from app.modules.transfer.application.bundle_archives import (
    BundleTargets,
    PlanStoredBundle,
)
from app.modules.transfer.application.bundle_export import (
    ExportBundleArchive,
    PlanBundleArchive,
)
from app.modules.transfer.application.bundle_files import (
    ExportBundle,
    GetCollectionExportOptions,
    ImportBundle,
    PlanBundleImport,
)
from app.modules.transfer.application.codecs import CodecRegistry
from app.modules.transfer.application.item_import import (
    InspectItemImport,
    PlanItemImport,
)
from app.modules.transfer.application.mapping_fit import FitMappings
from app.modules.transfer.application.saved_mappings import (
    CreateSavedMapping,
    DeleteSavedMapping,
    GetSavedMapping,
    ListSavedMappings,
    UpdateSavedMapping,
)
from app.modules.transfer.application.stored_imports import (
    DeleteItemImport,
    FitStoredMappings,
    GetItemImport,
    InspectStoredItemImport,
    ListItemImports,
    PlanStoredBundleImport,
    PlanStoredItemImport,
    QueueImportUndo,
    QueueItemImport,
    TableUploads,
    UploadItemImport,
)
from app.modules.transfer.ports.bundle_archive import BundleArchives, TableArchives
from app.modules.transfer.ports.import_file_store import ImportFileStore
from app.modules.transfer.ports.unit_of_work import TransferRepos, TransferUnitOfWork
from app.platform.app_info import load_app_info
from app.platform.config.transfer import get_transfer_settings
from app.platform.database import get_session_factory
from app.platform.units import duration_of
from app.shared_kernel.access_guard import AccessGuard
from app.shared_kernel.job_queue import JobQueue

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def get_transfer_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> TransferUnitOfWork:
    """Return a unit of work over the source links table, for commands."""
    return create_transfer_uow(session_factory)


async def get_transfer_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[TransferRepos]:
    """Return a read-only repository bundle, for queries."""
    async with session_factory() as session:
        yield build_transfer_repos(session)


def get_inspect_item_import_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
) -> InspectItemImport:
    return InspectItemImport(guard, presets, graph)


def get_fit_mappings_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
) -> FitMappings:
    return FitMappings(guard, graph)


def get_fit_stored_mappings_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    uploads: Annotated[TableUploads, Depends(get_table_uploads)],
    fit: Annotated[FitMappings, Depends(get_fit_mappings_use_case)],
) -> FitStoredMappings:
    return FitStoredMappings(repos, guard, uploads, fit)


def get_plan_item_import_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
) -> PlanItemImport:
    return PlanItemImport(repos, guard, presets, graph, places=get_place_lookup())


def get_import_file_store() -> ImportFileStore:
    """Return where uploaded import files wait."""
    return import_file_store()


def get_table_archives() -> TableArchives:
    """Return what opens uploaded zips of a CSV and its pictures."""
    return LocalTableArchives(
        import_file_store(), max_bytes=get_transfer_settings().max_file_size
    )


def get_table_uploads(
    store: Annotated[ImportFileStore, Depends(get_import_file_store)],
    archives: Annotated[TableArchives, Depends(get_table_archives)],
) -> TableUploads:
    """Return what opens an uploaded CSV, with its pictures when they came too."""
    settings = get_transfer_settings()
    return TableUploads(
        store,
        archives,
        settings.max_file_size,
        fetch_links=settings.fetch_linked_files,
    )


def get_upload_item_import_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    store: Annotated[ImportFileStore, Depends(get_import_file_store)],
    archives: Annotated[TableArchives, Depends(get_table_archives)],
) -> UploadItemImport:
    settings = get_transfer_settings()
    return UploadItemImport(
        uow,
        guard,
        store,
        archives,
        duration_of(settings.import_ttl),
        max_bundle_bytes=settings.max_file_size,
    )


def get_bundle_archives() -> BundleArchives:
    """Return what opens uploaded bundle files."""
    return LocalBundleArchives(
        import_file_store(), max_bytes=get_transfer_settings().max_file_size
    )


def get_list_item_imports_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListItemImports:
    return ListItemImports(repos, guard)


def get_get_item_import_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetItemImport:
    return GetItemImport(repos, guard)


def get_delete_item_import_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    store: Annotated[ImportFileStore, Depends(get_import_file_store)],
) -> DeleteItemImport:
    return DeleteItemImport(uow, guard, store)


def get_inspect_stored_item_import_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    uploads: Annotated[TableUploads, Depends(get_table_uploads)],
    inspect: Annotated[InspectItemImport, Depends(get_inspect_item_import_use_case)],
) -> InspectStoredItemImport:
    return InspectStoredItemImport(repos, guard, uploads, inspect)


def get_plan_stored_item_import_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    uploads: Annotated[TableUploads, Depends(get_table_uploads)],
    plan: Annotated[PlanItemImport, Depends(get_plan_item_import_use_case)],
) -> PlanStoredItemImport:
    return PlanStoredItemImport(repos, guard, uploads, plan)


def get_queue_item_import_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    jobs: Annotated[JobQueue, Depends(get_job_queue)],
) -> QueueItemImport:
    return QueueItemImport(uow, guard, jobs)


def get_queue_import_undo_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    jobs: Annotated[JobQueue, Depends(get_job_queue)],
) -> QueueImportUndo:
    return QueueImportUndo(uow, guard, jobs)


@lru_cache(maxsize=1)
def get_codecs() -> CodecRegistry:
    """Return every file format this server reads and writes (built once)."""
    return CodecRegistry([MenageristBundleCodec()])


def get_plan_bundle_import_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
) -> PlanBundleImport:
    return PlanBundleImport(
        guard, codecs, presets, graph, collections, load_app_info().version
    )


def get_plan_stored_bundle_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    archives: Annotated[BundleArchives, Depends(get_bundle_archives)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
) -> PlanStoredBundle:
    return PlanStoredBundle(
        guard,
        archives,
        codecs,
        BundleTargets(presets=presets, graph=graph, collections=collections),
        load_app_info().version,
    )


def get_plan_stored_bundle_import_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    plan: Annotated[PlanStoredBundle, Depends(get_plan_stored_bundle_use_case)],
) -> PlanStoredBundleImport:
    return PlanStoredBundleImport(repos, guard, plan)


def get_import_bundle_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
) -> ImportBundle:
    return ImportBundle(
        guard, codecs, presets, graph, collections, load_app_info().version
    )


def get_collection_export_options_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
) -> GetCollectionExportOptions:
    return GetCollectionExportOptions(
        guard, codecs, presets, graph, collections, load_app_info().version
    )


def get_export_bundle_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
) -> ExportBundle:
    return ExportBundle(
        guard, codecs, presets, graph, collections, load_app_info().version
    )


def get_plan_bundle_archive_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
    media: Annotated[MediaPackSource, Depends(get_media_pack_source)],
) -> PlanBundleArchive:
    return PlanBundleArchive(
        guard,
        codecs,
        presets,
        graph,
        collections,
        load_app_info().version,
        media=media,
        max_bytes=get_transfer_settings().max_file_size,
    )


def get_export_bundle_archive_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    codecs: Annotated[CodecRegistry, Depends(get_codecs)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
    media: Annotated[MediaPackSource, Depends(get_media_pack_source)],
) -> ExportBundleArchive:
    return ExportBundleArchive(
        guard,
        codecs,
        presets,
        graph,
        collections,
        load_app_info().version,
        media=media,
        max_bytes=get_transfer_settings().max_file_size,
        writer=ZipArchiveWriter(),
    )


def get_list_saved_mappings_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListSavedMappings:
    return ListSavedMappings(repos, guard)


def get_get_saved_mapping_use_case(
    repos: Annotated[TransferRepos, Depends(get_transfer_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetSavedMapping:
    return GetSavedMapping(repos, guard)


def get_create_saved_mapping_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreateSavedMapping:
    return CreateSavedMapping(uow, guard)


def get_update_saved_mapping_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdateSavedMapping:
    return UpdateSavedMapping(uow, guard)


def get_delete_saved_mapping_use_case(
    uow: Annotated[TransferUnitOfWork, Depends(get_transfer_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteSavedMapping:
    return DeleteSavedMapping(uow, guard)
