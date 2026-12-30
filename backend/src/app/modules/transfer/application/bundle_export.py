"""Export items with their pictures and files, as one zip."""

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.transfer.application.bundle_files import (
    BundleExporter,
    ExportBundleQuery,
)
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.domain.bundle import (
    MAX_FILE_CONNECTIONS,
    MAX_FILE_ITEMS,
    Bundle,
)
from app.modules.transfer.domain.bundle_archive import (
    MAX_ARCHIVE_FILES,
    MAX_ATTACHMENTS,
    MAX_BUNDLE_BYTES,
    MAX_MANIFEST_BYTES,
    ArchivedAttachment,
    ArchivedFile,
    ArchiveManifest,
    short_name,
)
from app.modules.transfer.domain.errors import InvalidBundleError
from app.modules.transfer.ports.targets import SourceFile
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.transfer.application.codecs import CodecRegistry
    from app.modules.transfer.ports.bundle_archive import ArchiveWriter
    from app.modules.transfer.ports.targets import (
        CollectionTarget,
        GraphTarget,
        MediaSource,
        OpenedFile,
        PresetTarget,
    )
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

# What the manifest takes for each attachment besides its own words, generously, so an
# export that is let through is never one the import then finds too large.
_LISTING_BYTES = 500


@dataclass(frozen=True, kw_only=True)
class ExportContents:
    """How many of each kind of thing an export's file holds."""

    items: int = 0
    connections: int = 0
    item_types: int = 0
    connection_types: int = 0
    saved_fields: int = 0
    collections: int = 0

    @classmethod
    def of(cls, bundle: Bundle) -> ExportContents:
        """Count what is in `bundle`."""
        return cls(
            items=len(bundle.items),
            connections=len(bundle.connections),
            item_types=len(bundle.item_types),
            connection_types=len(bundle.relationship_types),
            saved_fields=len(bundle.presets),
            collections=len(bundle.collections),
        )


@dataclass(frozen=True, kw_only=True)
class ArchivePlan:
    """What an export's file holds, its pictures and files, and whether they fit."""

    contents: ExportContents
    files: int
    files_size: int
    # Whether a location field gives away less than the exact place in the file.
    rounds_places: bool = False
    # Why the zip cannot be made, in words for the person, or None when it can.
    problem: str | None = None


@dataclass(frozen=True, kw_only=True)
class _Gathered:
    bundle: Bundle
    # The bundle file, encoded.
    data: bytes
    files: list[SourceFile]
    plan: ArchivePlan


class _ArchiveExporter(BundleExporter):
    def __init__(
        self,
        guard: AccessGuard,
        codecs: CodecRegistry,
        presets: PresetTarget,
        graph: GraphTarget,
        collections: CollectionTarget,
        app_version: str,
        *,
        media: MediaSource,
        max_bytes: int,
    ) -> None:
        """Initialise as `ExportBundle`, with the files and how large a zip may be."""
        super().__init__(guard, codecs, presets, graph, collections, app_version)
        self._media = media
        self._max_bytes = max_bytes

    async def _with_files(self, request: ExportBundleQuery) -> _Gathered:
        gathered = await self._gather(request)
        bundle = gathered.bundle
        codec = self._codecs.get(request.format)
        # A large export takes a while to write out, so not on the event loop.
        data = await asyncio.to_thread(lambda: _encoded(codec.encode(bundle)))
        files = await self._media.list_files(
            item_ids=[uuid.UUID(item.ref) for item in bundle.items],
            connection_ids=[c.entity_id for c in bundle.connections if c.entity_id],
        )
        size = sum(file.size for file in files)
        return _Gathered(
            bundle=bundle,
            data=data,
            files=files,
            plan=ArchivePlan(
                contents=ExportContents.of(bundle),
                files=len(files),
                files_size=size,
                rounds_places=gathered.rounds_places,
                problem=self._problem(bundle, files, len(data)),
            ),
        )

    def _problem(
        self, bundle: Bundle, files: list[SourceFile], encoded: int
    ) -> str | None:
        """Why it does not fit in one zip, by the limits the import holds it to."""
        if (
            encoded > MAX_BUNDLE_BYTES
            or len(bundle.items) > MAX_FILE_ITEMS
            or len(bundle.connections) > MAX_FILE_CONNECTIONS
        ):
            return "There are too many items for one zip. Export fewer at a time."
        size = sum(file.size for file in files)
        listing = sum(_listing_size(file) for file in files)
        if size + encoded + listing > self._max_bytes:
            megabytes = self._max_bytes // (1024 * 1024)
            return (
                f"This is more than the {megabytes:,} MB one zip may hold. Export "
                + "fewer items at a time."
            )
        if (
            listing > MAX_MANIFEST_BYTES
            or len(files) > MAX_ATTACHMENTS
            or len({file.asset_id for file in files}) > MAX_ARCHIVE_FILES
        ):
            return (
                f"There are more than {MAX_ARCHIVE_FILES:,} pictures and files. "
                + "Export fewer items at a time."
            )
        return None


class PlanBundleArchive(_ArchiveExporter, UseCase[ExportBundleQuery, ArchivePlan]):
    """Say how many files an export would take with it, before making it.

    Raises:
        InvalidBundleError: there is nothing to export.
        NotFoundError: an id is not one of the person's own.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_READ)

    async def _handle(self, request: ExportBundleQuery, actor: Actor) -> ArchivePlan:
        """Gather it as the export would, and count."""
        return (await self._with_files(request)).plan


@dataclass(frozen=True, kw_only=True)
class ExportBundleArchiveQuery:
    """What to write, and whether photos keep where they were taken."""

    export: ExportBundleQuery
    remove_location: bool = True


class ExportBundleArchive(
    _ArchiveExporter, UseCase[ExportBundleArchiveQuery, AsyncGenerator[bytes]]
):
    """Write what `ExportBundle` does, with its pictures and files, as a zip.

    The zip is made as it is read, so nothing is stored and little is held in memory.
    Everything that can be refused is refused before the first byte.

    Raises:
        InvalidBundleError: there is nothing to export, or too much for one zip.
        NotFoundError: an id is not one of the person's own.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_READ)

    def __init__(
        self,
        guard: AccessGuard,
        codecs: CodecRegistry,
        presets: PresetTarget,
        graph: GraphTarget,
        collections: CollectionTarget,
        app_version: str,
        *,
        media: MediaSource,
        max_bytes: int,
        writer: ArchiveWriter,
    ) -> None:
        """Initialise as the plan, with what writes the zip."""
        super().__init__(
            guard,
            codecs,
            presets,
            graph,
            collections,
            app_version,
            media=media,
            max_bytes=max_bytes,
        )
        self._writer = writer

    async def _handle(
        self, request: ExportBundleArchiveQuery, actor: Actor
    ) -> AsyncGenerator[bytes]:
        """Gather everything and check it fits, then hand back the zip to stream."""
        gathered = await self._with_files(request.export)
        if gathered.plan.problem is not None:
            raise InvalidBundleError(gathered.plan.problem)
        return self._write(gathered, remove_location=request.remove_location)

    async def _write(
        self, gathered: _Gathered, *, remove_location: bool
    ) -> AsyncGenerator[bytes]:
        writer = self._writer.start()
        # Compressing it takes a while too.
        for chunk in await asyncio.to_thread(
            lambda: list(writer.bundle(gathered.data))
        ):
            yield chunk
        listing = _Listing(gathered.bundle)
        for source in gathered.files:
            if not listing.has_read(source):
                opened = await self._media.open(source, remove_location=remove_location)
                file = listing.read(source, opened)
                if opened is not None and file is not None:
                    async for chunk in writer.file(file, opened.chunks):
                        yield chunk
            listing.attach(source)
        for chunk in await asyncio.to_thread(
            lambda: list(writer.finish(listing.manifest()))
        ):
            yield chunk


class _Listing:
    """What has gone into the zip so far, for the manifest at its end."""

    def __init__(self, bundle: Bundle) -> None:
        self._items = {uuid.UUID(item.ref): item.ref for item in bundle.items}
        self._connections = {c.entity_id: n for n, c in enumerate(bundle.connections)}
        self._files: dict[str, ArchivedFile] = {}
        self._attachments: list[ArchivedAttachment] = []
        # Each stored file's checksum, or `None` for one whose bytes are missing.
        self._checksums: dict[uuid.UUID, str | None] = {}

    def has_read(self, source: SourceFile) -> bool:
        """Whether the stored file was opened already, for something else it is on."""
        return source.asset_id in self._checksums

    def read(
        self, source: SourceFile, opened: OpenedFile | None
    ) -> ArchivedFile | None:
        """Note an opened file, and return it if the zip does not hold it yet."""
        if opened is None:
            logger.warning("exported without a missing file", asset_id=source.asset_id)
            self._checksums[source.asset_id] = None
            return None
        self._checksums[source.asset_id] = opened.sha256
        if opened.sha256 in self._files:
            return None
        file = ArchivedFile(
            sha256=opened.sha256, size=opened.size, content_type=source.content_type
        )
        self._files[file.sha256] = file
        return file

    def attach(self, source: SourceFile) -> None:
        """Note what the file is on, unless its bytes are missing."""
        sha256 = self._checksums[source.asset_id]
        if sha256 is None:
            return
        self._attachments.append(
            ArchivedAttachment(
                sha256=sha256,
                filename=short_name(source.filename),
                item_ref=self._items.get(source.entity_id),
                connection=self._connections.get(source.entity_id),
                cover=source.cover,
                field_key=source.field_key,
                source_provider=source.source_provider,
                source_ref=source.source_ref,
            )
        )

    def manifest(self) -> ArchiveManifest:
        """Everything noted."""
        return ArchiveManifest(
            files=tuple(self._files.values()), attachments=tuple(self._attachments)
        )


def _listing_size(file: SourceFile) -> int:
    words = (file.filename, file.content_type, file.field_key, file.source_ref)
    return _LISTING_BYTES + sum(len(word.encode()) for word in words if word)


def _encoded(data: Mapping[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode()
