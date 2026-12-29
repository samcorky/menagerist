"""Uploaded bundle files, a zip or plain JSON, read without trusting them."""

import asyncio
import hashlib
import json
import zipfile
import zlib
from contextlib import asynccontextmanager
from io import BytesIO
from typing import IO, TYPE_CHECKING, Any, BinaryIO, Final, cast

from app.modules.transfer.domain.bundle_archive import (
    BUNDLE_MEMBER,
    MANIFEST_MEMBER,
    MAX_ARCHIVE_FILES,
    MAX_BUNDLE_BYTES,
    MAX_MANIFEST_BYTES,
    ArchivedFile,
    ArchiveManifest,
    is_media_member,
    manifest_from_data,
)
from app.modules.transfer.domain.errors import InvalidBundleError
from app.shared_kernel.errors import noted

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping

    from app.modules.transfer.adapters.storage.in_memory_import_files import (
        InMemoryImportFileStore,
    )
    from app.modules.transfer.adapters.storage.local_import_files import (
        LocalImportFileStore,
    )
    from app.modules.transfer.ports.bundle_archive import BundleArchive

_CHUNK: Final = 1024 * 1024
_ZIP_START: Final = b"PK"
# A zip's own listing is read whole before any of it can be checked, so reads are capped
# at what `MAX_ARCHIVE_FILES` entries need.
_MAX_READ: Final = 8 * 1024 * 1024
_METHODS: Final = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_NOT_JSON: Final = "This file isn't valid JSON."
_DAMAGED: Final = "This zip is damaged or incomplete. Make it again."
# What reading a broken or hostile zip can raise.
_BROKEN = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    OSError,
    NotImplementedError,
    RuntimeError,
    ValueError,
)


class _CappedSource:
    """A file that refuses one very large read, whatever size a zip claims to be."""

    def __init__(self, source: BinaryIO) -> None:
        self._source = source

    def read(self, size: int = -1) -> bytes:
        """Read up to `size` bytes, if that is a sane amount."""
        if size < 0 or size > _MAX_READ:
            raise zipfile.BadZipFile("a single read is too large")
        return self._source.read(size)

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        """Everything else is the file's own."""
        return getattr(self._source, name)


def _too_large(max_bytes: int) -> str:
    megabytes = max_bytes // (1024 * 1024)
    return f"The zip unpacks to more than this server allows ({megabytes:,} MB)."


def open_zip(source: BinaryIO) -> zipfile.ZipFile:
    """Read a zip's listing, with how much of it is read at once capped.

    Raises:
        InvalidBundleError: it is not a whole zip.
    """
    try:
        return zipfile.ZipFile(cast("BinaryIO", _CappedSource(source)))
    except _BROKEN as exc:
        raise InvalidBundleError(_DAMAGED) from exc


def checked_members(
    archive: zipfile.ZipFile,
    max_bytes: int,
    ignore: Callable[[str], bool] = lambda _: False,
) -> dict[str, zipfile.ZipInfo]:
    """The files in a zip by name, if we can read them all and together they fit.

    Those whose name `ignore` picks are left out, and never read.

    Raises:
        InvalidBundleError: one is repeated, encrypted or packed in a way we do not
            read, or there is too much.
    """
    members: dict[str, zipfile.ZipInfo] = {}
    for info in archive.infolist():
        # Most tools add the folders themselves when a person zips one.
        if info.is_dir() or ignore(info.filename):
            continue
        if info.filename in members:
            raise InvalidBundleError(
                f"The zip holds an unexpected file: {info.filename}"
            )
        if info.flag_bits & 0x1 or info.compress_type not in _METHODS:
            raise InvalidBundleError("The zip is packed in a way we cannot read.")
        members[info.filename] = info
    if len(members) > MAX_ARCHIVE_FILES + 2:
        raise InvalidBundleError("The zip holds too many files.")
    # Its size unpacked, so a small upload cannot fill the disk.
    if sum(info.file_size for info in members.values()) > max_bytes:
        raise InvalidBundleError(_too_large(max_bytes))
    return members


async def read_member(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo
) -> AsyncGenerator[bytes]:
    """Stream one member in parts; the zip's own checksum is checked at the end.

    Raises:
        InvalidBundleError: it is damaged.
    """
    member: IO[bytes] | None = None
    try:
        member = await asyncio.to_thread(archive.open, info)
        while chunk := await asyncio.to_thread(member.read, _CHUNK):
            yield chunk
    except _BROKEN as exc:
        raise noted(InvalidBundleError(_DAMAGED), f"read {info.filename}") from exc
    finally:
        if member is not None:
            member.close()


def _json(data: bytes) -> Mapping[str, Any]:
    try:
        value = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise InvalidBundleError(_NOT_JSON) from exc
    if not isinstance(value, dict):
        raise InvalidBundleError("This isn't a file Menagerist exported.")
    return value


class JsonBundleArchive:
    """A plain bundle file, which holds no files."""

    def __init__(self, source: BinaryIO) -> None:
        self._source = source

    async def manifest(self) -> ArchiveManifest:
        """Nothing is attached."""
        return ArchiveManifest()

    async def bundle(self) -> Mapping[str, Any]:
        """Parse the whole file."""

        def load() -> Mapping[str, Any]:
            data = self._source.read(MAX_BUNDLE_BYTES + 1)
            if len(data) > MAX_BUNDLE_BYTES:
                raise InvalidBundleError("The file is too large to read.")
            return _json(data)

        return await asyncio.to_thread(load)

    async def read(self, file: ArchivedFile) -> AsyncGenerator[bytes]:
        """There is nothing to read."""
        raise InvalidBundleError(f"The file does not hold {file.sha256}.")
        yield b""


class ZipBundleArchive:
    """A zip of a bundle and its files, whose members are all checked on opening."""

    def __init__(self, source: BinaryIO, *, max_bytes: int) -> None:
        self._zip = open_zip(source)
        self._members = checked_members(self._zip, max_bytes)
        self._max_bytes = max_bytes
        # Neither of the two zips that can be imported: this one, or a CSV's.
        if MANIFEST_MEMBER not in self._members:
            raise InvalidBundleError(
                "This zip has no CSV in it, and is not one Menagerist exported. To "
                + "import a spreadsheet with its pictures, save it as a CSV first."
            )
        for name in self._members:
            if name not in {MANIFEST_MEMBER, BUNDLE_MEMBER} and not is_media_member(
                name
            ):
                raise InvalidBundleError(f"The zip holds an unexpected file: {name}")

    async def manifest(self) -> ArchiveManifest:
        """Read the manifest and check it lists exactly the files that are there."""
        return await asyncio.to_thread(self._manifest)

    def _manifest(self) -> ArchiveManifest:
        manifest = manifest_from_data(self._load(MANIFEST_MEMBER, MAX_MANIFEST_BYTES))
        there = {name for name in self._members if is_media_member(name)}
        if there != {file.member for file in manifest.files}:
            raise InvalidBundleError(_DAMAGED)
        for file in manifest.files:
            if self._members[file.member].file_size != file.size:
                raise InvalidBundleError(_DAMAGED)
        # One file attached many times is stored as many times.
        if manifest.attached_size > self._max_bytes:
            raise InvalidBundleError(_too_large(self._max_bytes))
        return manifest

    async def bundle(self) -> Mapping[str, Any]:
        """Read the bundle file."""
        return await asyncio.to_thread(self._load, BUNDLE_MEMBER, MAX_BUNDLE_BYTES)

    def _load(self, name: str, limit: int) -> Mapping[str, Any]:
        """Parse one of the two JSON files. It blocks, so run it in a thread."""
        info = self._members.get(name)
        if info is None:
            raise InvalidBundleError("This zip is not one Menagerist exported.")
        if info.file_size > limit:
            raise InvalidBundleError(f"The zip's {name} is too large to read.")
        try:
            # In parts: `ZipFile.read` unpacks everything before it looks at the size.
            with self._zip.open(info) as member:
                data = b"".join(iter(lambda: member.read(_CHUNK), b""))
        except _BROKEN as exc:
            raise noted(InvalidBundleError(_DAMAGED), f"read {name}") from exc
        try:
            return _json(data)
        except InvalidBundleError as error:
            error.add_note(f"read {name}")
            raise

    async def read(self, file: ArchivedFile) -> AsyncGenerator[bytes]:
        """Stream a file and check it is the one listed."""
        info = self._members.get(file.member)
        if info is None:
            raise InvalidBundleError(_DAMAGED)
        digest = hashlib.sha256()
        size = 0
        async for chunk in read_member(self._zip, info):
            size += len(chunk)
            digest.update(chunk)
            yield chunk
        if size != file.size or digest.hexdigest() != file.sha256:
            raise InvalidBundleError(_DAMAGED)


def open_archive(source: BinaryIO, *, max_bytes: int) -> BundleArchive:
    """Read `source` as a zip if it starts like one, otherwise as plain JSON.

    Raises:
        InvalidBundleError: it is a zip we cannot or will not read.
    """
    start = source.read(len(_ZIP_START))
    source.seek(0)
    if start == _ZIP_START:
        return ZipBundleArchive(source, max_bytes=max_bytes)
    return JsonBundleArchive(source)


class _Archives:
    """`BundleArchives` over whatever opens a stored upload."""

    def __init__(
        self,
        source: Callable[[uuid.UUID, uuid.UUID], BinaryIO | None],
        max_bytes: int,
    ) -> None:
        self._source = source
        self._max_bytes = max_bytes

    @asynccontextmanager
    async def open(
        self, owner_id: uuid.UUID, import_id: uuid.UUID
    ) -> AsyncIterator[BundleArchive | None]:
        """Open a stored file for as long as the block runs."""
        source = await asyncio.to_thread(self._source, owner_id, import_id)
        if source is None:
            yield None
            return
        try:
            yield await asyncio.to_thread(
                open_archive, source, max_bytes=self._max_bytes
            )
        finally:
            await asyncio.to_thread(source.close)


class LocalBundleArchives(_Archives):
    """Bundle files among the uploads on disk."""

    def __init__(self, store: LocalImportFileStore, *, max_bytes: int) -> None:
        super().__init__(store.open_file, max_bytes)


class InMemoryBundleArchives(_Archives):
    """Bundle files in an in-memory upload store, for tests."""

    def __init__(
        self, store: InMemoryImportFileStore, *, max_bytes: int = 64 * 1024 * 1024
    ) -> None:
        def source(owner_id: uuid.UUID, import_id: uuid.UUID) -> BinaryIO | None:
            data = store.files.get((owner_id, import_id))
            return None if data is None else BytesIO(data)

        super().__init__(source, max_bytes)
