"""Background imports of CSV and exported bundle files, composed across modules.

An import runs as its owner, over the same preset and graph targets as a request
of theirs, so the job is composed here rather than in the transfer module.
"""

from typing import TYPE_CHECKING, Final

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.collection_history import (
    build_collection_history,
)
from app.entrypoints.api.shared.bridges.import_actors import build_import_actors
from app.entrypoints.api.shared.bridges.import_undo import ModulesImportUndoer
from app.entrypoints.api.shared.bridges.transfer_media import (
    build_media_pack_source,
    build_media_pack_target,
)
from app.entrypoints.api.shared.bridges.transfer_places import get_place_lookup
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    PresetPackTarget,
    build_collection_stores,
    build_graph_stores,
    build_preset_stores,
)
from app.entrypoints.api.shared.progress import make_reporter
from app.modules.media.adapters.storage.local_filesystem import (
    LocalFilesystemMediaStorage,
)
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.adapters.persistence.unit_of_work import create_transfer_uow
from app.modules.transfer.adapters.scheduling.import_progress import (
    ItemImportProgressSink,
)
from app.modules.transfer.adapters.storage.bundle_archives import LocalBundleArchives
from app.modules.transfer.adapters.storage.local_import_files import import_file_store
from app.modules.transfer.adapters.storage.table_archives import LocalTableArchives
from app.modules.transfer.adapters.storage.web_files import OutboundWebFiles
from app.modules.transfer.application.bundle_archives import (
    BundleTargets,
    ImportStoredBundle,
)
from app.modules.transfer.application.codecs import CodecRegistry
from app.modules.transfer.application.item_import import ImportItems
from app.modules.transfer.application.picture_attacher import PictureAttacher
from app.modules.transfer.application.stored_imports import (
    ITEM_IMPORTS_JOB,
    RecordItemImportProgress,
    RunQueuedImports,
    RunQueuedImportsCommand,
    TableUploads,
)
from app.modules.transfer.application.undo_item_import import UndoItemImport
from app.platform.config.media import get_media_settings
from app.platform.config.retention import get_retention_settings
from app.platform.config.transfer import get_transfer_settings
from app.platform.database import get_session_factory
from app.platform.outbound_http import outbound_http
from app.platform.units import duration_of
from app.shared_kernel.jobs import JobContribution, JobDefinition, Lane, job
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.transfer.ports.import_file_store import ImportFileStore
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter


def build_run_queued_imports(
    session_factory: async_sessionmaker[AsyncSession],
    store: ImportFileStore,
) -> RunQueuedImports:
    """The drain, with each import, or undo of one, built over its owner's targets."""
    guard = get_access_guard()
    web_files = (
        OutboundWebFiles(
            outbound_http(), max_bytes=get_media_settings().max_upload_size
        )
        if get_transfer_settings().fetch_linked_files
        else None
    )

    def importer(
        actor: Actor, progress: ProgressReporter, run_id: uuid.UUID
    ) -> ImportItems:
        return ImportItems(
            create_transfer_uow(session_factory),
            guard,
            PresetPackTarget(build_preset_stores(session_factory), actor),
            GraphPackTarget(build_graph_stores(session_factory), actor, run_id=run_id),
            progress,
            places=get_place_lookup(),
            attacher=PictureAttacher(
                build_media_pack_target(session_factory, actor, run_id),
                build_media_pack_source(session_factory, actor),
                web_files,
            ),
        )

    codecs = CodecRegistry([MenageristBundleCodec()])
    settings = get_transfer_settings()
    local, max_bytes = import_file_store(), settings.max_file_size
    archives = LocalBundleArchives(local, max_bytes=max_bytes)
    uploads = TableUploads(
        store,
        LocalTableArchives(local, max_bytes=max_bytes),
        max_bytes,
        fetch_links=settings.fetch_linked_files,
    )

    def bundle_importer(
        actor: Actor, progress: ProgressReporter, run_id: uuid.UUID
    ) -> ImportStoredBundle:
        return ImportStoredBundle(
            guard,
            archives,
            codecs,
            BundleTargets(
                presets=PresetPackTarget(build_preset_stores(session_factory), actor),
                graph=GraphPackTarget(
                    build_graph_stores(session_factory), actor, run_id=run_id
                ),
                collections=CollectionPackTarget(
                    build_collection_stores(session_factory, build_collection_history),
                    actor,
                    run_id=run_id,
                ),
            ),
            build_media_pack_target(session_factory, actor, run_id),
            progress,
        )

    undoer = ModulesImportUndoer(
        session_factory, LocalFilesystemMediaStorage(get_media_settings().storage_path)
    )

    def reporter(import_id: uuid.UUID) -> ProgressReporter:
        return make_reporter(
            ItemImportProgressSink(
                lambda: RecordItemImportProgress(
                    create_transfer_uow(session_factory), guard
                ),
                import_id,
            )
        )

    return RunQueuedImports(
        lambda: create_transfer_uow(session_factory),
        guard,
        store,
        uploads,
        build_import_actors(session_factory),
        importer,
        bundle_importer,
        lambda actor, progress: UndoItemImport(
            create_transfer_uow(session_factory), guard, undoer, progress
        ),
        undoer,
        reporter,
        duration_of(get_retention_settings().deleted_ttl),
    )


_SCHEDULE_KEY: Final = "transfer.item_imports_schedule"
# An import asks for the job when it is queued; this catches one whose request was lost.
_SCHEDULE: Final = "*/15 * * * *"


@job(
    JobDefinition(
        job_key=ITEM_IMPORTS_JOB,
        lane=Lane.HEAVY,
        schedule_key=_SCHEDULE_KEY,
        title="Run waiting imports",
        description=(
            "Imports the files people have queued, one at a time, taking turns "
            + "between people. It starts by itself when someone runs an import."
        ),
    )
)
async def run_item_imports(
    actor: Actor, progress: ProgressReporter = NULL_PROGRESS
) -> None:
    """Run every queued import until none is waiting."""
    await build_run_queued_imports(get_session_factory(), import_file_store()).handle(
        RunQueuedImportsCommand(), actor
    )


def import_job_contribution() -> JobContribution:
    """The job that runs queued imports, and how often it checks."""
    return JobContribution.from_handlers(
        run_item_imports, schedules=lambda: {_SCHEDULE_KEY: _SCHEDULE}
    )
