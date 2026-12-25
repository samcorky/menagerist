"""Import an uploaded bundle file with its pictures and files.

The preview reads what the file says; the import, on the worker, first reads every file
through and checks it, so a damaged one is refused before anything is written.
"""

import asyncio
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.transfer.application.codecs import CodecRegistry  # noqa: TC001
from app.modules.transfer.application.extras import BundleExtras
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.application.pipeline import apply_bundle, plan_bundle
from app.modules.transfer.domain.bundle import Bundle
from app.modules.transfer.domain.bundle_archive import (
    ArchivedAttachment,
    ArchiveManifest,
    check_attachments,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import (
    InvalidBundleError,
    InvalidImportStateError,
)
from app.modules.transfer.domain.item_import import (
    MAX_REFUSED_LISTED,
    ImportOutcome,
    RefusedFile,
)
from app.modules.transfer.domain.plan import ClashPolicy, Plan, PlanAction
from app.modules.transfer.ports.targets import (
    CollectionTarget,
    GraphTarget,
    PresetTarget,
)
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.progress import NULL_PROGRESS, Phase
from app.shared_kernel.version import is_newer

if TYPE_CHECKING:
    from app.modules.transfer.application.pipeline import AppliedBundle
    from app.modules.transfer.ports.bundle_archive import BundleArchive, BundleArchives
    from app.modules.transfer.ports.targets import MediaTarget
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter

logger = structlog.get_logger()

FILE_GONE = "The uploaded file is no longer stored. Upload it again."
BUNDLE_PHASES = (
    Phase(key="check", label="Checking the files", weight=2, unit="bytes"),
    Phase(key="add", label="Adding items", weight=3),
    Phase(key="files", label="Adding pictures and files", weight=5),
)
_ADDED = frozenset({EntityKind.ITEM, EntityKind.CONNECTION})


@dataclass(frozen=True, kw_only=True)
class BundleTargets:
    """Where a bundle's content goes, all acting as one person."""

    presets: PresetTarget
    graph: GraphTarget
    collections: CollectionTarget


@dataclass(frozen=True, kw_only=True)
class _Opened:
    data: Mapping[str, Any]
    bundle: Bundle
    manifest: ArchiveManifest


async def _read(archive: BundleArchive | None, codecs: CodecRegistry) -> _Opened:
    """Read and check everything but the files' own bytes."""
    if archive is None:
        raise InvalidImportStateError(FILE_GONE)
    manifest = await archive.manifest()
    data = await archive.bundle()
    if data.get("format") not in codecs.formats:
        raise InvalidBundleError("This isn't a file Menagerist exported.")
    codec = codecs.get(data.get("format"))
    # A large file takes a while to read through, so not on the event loop.
    bundle = await asyncio.to_thread(codec.decode, data)
    await asyncio.to_thread(check_attachments, manifest, data)
    return _Opened(data=data, bundle=bundle, manifest=manifest)


@dataclass(frozen=True, kw_only=True)
class StoredBundlePlan:
    """What importing an uploaded bundle would add, and the files that come with it."""

    plan: Plan
    files: int
    files_size: int


@dataclass(frozen=True, kw_only=True)
class PlanStoredBundleQuery:
    """An uploaded bundle file."""

    import_id: uuid.UUID


class PlanStoredBundle(UseCase[PlanStoredBundleQuery, StoredBundlePlan]):
    """Say what importing an uploaded bundle would do; nothing is written.

    Raises:
        InvalidImportStateError: the file is no longer stored.
        ValidationError: the file, or something in it, is not valid.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    def __init__(
        self,
        guard: AccessGuard,
        archives: BundleArchives,
        codecs: CodecRegistry,
        targets: BundleTargets,
        app_version: str,
    ) -> None:
        """Initialise with the uploads, the codecs, the targets and our version."""
        self._guard = guard
        self._archives = archives
        self._codecs = codecs
        self._targets = targets
        self._app_version = app_version

    async def _handle(
        self, request: PlanStoredBundleQuery, actor: Actor
    ) -> StoredBundlePlan:
        """Read the file and plan it against what the person has."""
        async with self._archives.open(actor.id, request.import_id) as archive:
            opened = await _read(archive, self._codecs)
        plan = await plan_bundle(
            opened.bundle,
            self._targets.presets,
            self._targets.graph,
            clash=ClashPolicy.SKIP,
            extras=BundleExtras(collections=self._targets.collections),
        )
        return StoredBundlePlan(
            plan=replace(
                plan,
                made_by_newer_version=is_newer(
                    opened.bundle.app_version, self._app_version
                ),
            ),
            files=len(opened.manifest.attachments),
            files_size=opened.manifest.attached_size,
        )


@dataclass(frozen=True, kw_only=True)
class ImportStoredBundleCommand:
    """An uploaded bundle file to import now."""

    import_id: uuid.UUID


class ImportStoredBundle(UseCase[ImportStoredBundleCommand, ImportOutcome]):
    """Check every file, add what the bundle holds, then attach the files.

    A file the person could not have uploaded by hand (too large, or a picture that
    cannot be read) is left out and named in the outcome; its item is still added.

    Raises:
        InvalidImportStateError: the file is no longer stored.
        ValidationError: the file, or something in it, is not valid.
        BundleConflictError: the plan has problems.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    def __init__(
        self,
        guard: AccessGuard,
        archives: BundleArchives,
        codecs: CodecRegistry,
        targets: BundleTargets,
        media: MediaTarget,
        progress: ProgressReporter = NULL_PROGRESS,
    ) -> None:
        """Initialise with the uploads, the codecs and the targets."""
        self._guard = guard
        self._archives = archives
        self._codecs = codecs
        self._targets = targets
        self._media = media
        self._progress = progress

    async def _handle(
        self, request: ImportStoredBundleCommand, actor: Actor
    ) -> ImportOutcome:
        """Read, check, add and attach, in that order."""
        progress = self._progress
        await progress.begin(BUNDLE_PHASES)
        async with self._archives.open(actor.id, request.import_id) as archive:
            opened = await _read(archive, self._codecs)
            assert archive is not None
            await progress.start("check", total=opened.manifest.total_size)
            for file in opened.manifest.files:
                async for chunk in archive.read(file):
                    await progress.advance(len(chunk))
            applied = await self._add(opened.bundle)
            refused = await self._attach(archive, opened.manifest, applied)
        await progress.done()
        attached = len(opened.manifest.attachments) - len(refused)
        logger.info(
            "bundle file imported", created=applied.total_created, files=attached
        )
        return ImportOutcome(
            items_added=applied.created.get(EntityKind.ITEM, 0),
            connections_added=applied.created.get(EntityKind.CONNECTION, 0),
            files_added=attached,
            files_refused=len(refused),
            refused=tuple(refused[:MAX_REFUSED_LISTED]),
        )

    async def _add(self, bundle: Bundle) -> AppliedBundle:
        """Plan again, as things may have changed since the preview, then apply."""
        targets = self._targets
        extras = BundleExtras(collections=targets.collections)
        plan = await plan_bundle(
            bundle,
            targets.presets,
            targets.graph,
            clash=ClashPolicy.SKIP,
            extras=extras,
        )
        adding = sum(
            1
            for entity in plan.entities
            if entity.kind in _ADDED and entity.action is PlanAction.CREATE
        )
        await self._progress.start("add", total=adding)
        return await apply_bundle(
            plan,
            bundle,
            targets.presets,
            targets.graph,
            extras=extras,
            progress=self._progress,
        )

    async def _attach(
        self,
        archive: BundleArchive,
        manifest: ArchiveManifest,
        applied: AppliedBundle,
    ) -> list[RefusedFile]:
        """Attach each file to what it belongs to, and return the ones refused."""
        await self._progress.start("files", total=len(manifest.attachments))
        files = manifest.by_sha256()
        refused: list[RefusedFile] = []
        for attachment in manifest.attachments:
            file = files[attachment.sha256]
            entity_id = _owner(attachment, applied)
            if entity_id is None:
                reason: str | None = "What it belongs to was not added."
            else:
                try:
                    reason = await self._media.attach(
                        attachment,
                        content_type=file.content_type,
                        entity_id=entity_id,
                        chunks=archive.read(file),
                    )
                except Exception:
                    # The items are in by now, so failing the import would only invite
                    # running it again, which adds them all twice.
                    logger.exception("bundle file not attached", sha256=file.sha256)
                    reason = "It could not be saved."
            if reason is not None:
                refused.append(RefusedFile(filename=attachment.filename, reason=reason))
            await self._progress.advance()
        return refused


def _owner(attachment: ArchivedAttachment, applied: AppliedBundle) -> uuid.UUID | None:
    """What the attachment's item or connection became, if it was added."""
    if attachment.connection is not None:
        return applied.connection_ids.get(attachment.connection)
    return applied.item_ids.get(attachment.item_ref or "")
