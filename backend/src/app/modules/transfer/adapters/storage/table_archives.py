"""Uploaded zips of a CSV and its pictures, read without trusting them."""

import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
from typing import TYPE_CHECKING, BinaryIO

from app.modules.transfer.adapters.storage.bundle_archives import (
    checked_members,
    open_zip,
    read_member,
)
from app.modules.transfer.domain.bundle_archive import MANIFEST_MEMBER
from app.modules.transfer.domain.errors import (
    InvalidBundleError,
    InvalidImportFileError,
)
from app.modules.transfer.domain.table_files import TableFile
from app.modules.transfer.domain.tabular import MAX_IMPORT_BYTES

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, AsyncIterator, Callable
    from zipfile import ZipInfo

    from app.modules.transfer.adapters.storage.in_memory_import_files import (
        InMemoryImportFileStore,
    )
    from app.modules.transfer.adapters.storage.local_import_files import (
        LocalImportFileStore,
    )

# The bit in a zip entry that says its name is UTF-8.
_SAYS_UTF8 = 0x800


def _is_clutter(name: str) -> bool:
    """Whether a computer added the file by itself when the zip was made."""
    parts = name.replace("\\", "/").split("/")
    # A Mac keeps what a file system cannot hold in a twin named `._` and its name.
    return (
        "__MACOSX" in parts
        or parts[-1].startswith("._")
        or parts[-1].casefold() in {".ds_store", "thumbs.db", "desktop.ini"}
    )


def _is_table(name: str) -> bool:
    return name.casefold().endswith(".csv") and not _is_clutter(name)


def _readable(info: ZipInfo) -> str:
    """The name as the person wrote it.

    A Mac stores UTF-8 without saying so, which is then read as a DOS code page.
    """
    if info.flag_bits & _SAYS_UTF8:
        return info.filename
    try:
        return info.filename.encode("cp437").decode()
    except UnicodeError:
        return info.filename


class ZipTableArchive:
    """A zip with one CSV in it, at any depth."""

    def __init__(self, source: BinaryIO, *, max_bytes: int) -> None:
        try:
            self._zip = open_zip(source)
            self._members = checked_members(self._zip, max_bytes, _is_clutter)
        except InvalidBundleError as error:
            raise InvalidImportFileError(str(error)) from error
        tables = [name for name in self._members if _is_table(name)]
        if len(tables) != 1:
            raise InvalidImportFileError(
                "The zip needs one CSV beside its pictures"
                + (f", not {len(tables)}." if tables else ".")
            )
        self._table = self._members.pop(tables[0])
        self._files = {_readable(info): info for info in self._members.values()}

    async def table(self) -> bytes:
        """Read the CSV whole, up to the limit a CSV has on its own."""
        if self._table.file_size > MAX_IMPORT_BYTES:
            raise InvalidImportFileError(
                f"The CSV is over the {MAX_IMPORT_BYTES // (1024 * 1024)} MB limit."
            )
        return b"".join([chunk async for chunk in self._stream(self._table)])

    async def files(self) -> tuple[TableFile, ...]:
        """Every other file, leaving out what computers add by themselves."""
        return tuple(
            TableFile(name=name, size=info.file_size)
            for name, info in self._files.items()
        )

    def read(self, file: TableFile) -> AsyncGenerator[bytes]:
        """Stream one of `files`."""
        return self._stream(self._files[file.name])

    async def _stream(self, info: ZipInfo) -> AsyncGenerator[bytes]:
        try:
            async for chunk in read_member(self._zip, info):
                yield chunk
        except InvalidBundleError as error:
            raise InvalidImportFileError(
                f"'{_readable(info)}' in the zip is damaged."
            ) from error


class _TableArchives:
    """`TableArchives` over whatever opens a stored upload."""

    def __init__(
        self,
        source: Callable[[uuid.UUID, uuid.UUID], BinaryIO | None],
        max_bytes: int,
    ) -> None:
        self._source = source
        self._max_bytes = max_bytes

    async def holds_table(self, owner_id: uuid.UUID, import_id: uuid.UUID) -> bool:
        """Look at the names alone; a zip that cannot be read has none."""

        def look() -> bool:
            source = self._source(owner_id, import_id)
            if source is None:
                return False
            with source:
                try:
                    names = open_zip(source).namelist()
                except InvalidBundleError:
                    return False
            return MANIFEST_MEMBER not in names and any(map(_is_table, names))

        return await asyncio.to_thread(look)

    @asynccontextmanager
    async def open(
        self, owner_id: uuid.UUID, import_id: uuid.UUID
    ) -> AsyncIterator[ZipTableArchive | None]:
        """Open a stored zip for as long as the block runs."""
        source = await asyncio.to_thread(self._source, owner_id, import_id)
        if source is None:
            yield None
            return
        try:
            yield await asyncio.to_thread(
                ZipTableArchive, source, max_bytes=self._max_bytes
            )
        finally:
            await asyncio.to_thread(source.close)


class LocalTableArchives(_TableArchives):
    """Zips among the uploads on disk."""

    def __init__(self, store: LocalImportFileStore, *, max_bytes: int) -> None:
        super().__init__(store.open_file, max_bytes)


class InMemoryTableArchives(_TableArchives):
    """Zips in an in-memory upload store, for tests."""

    def __init__(
        self, store: InMemoryImportFileStore, *, max_bytes: int = 64 * 1024 * 1024
    ) -> None:
        def source(owner_id: uuid.UUID, import_id: uuid.UUID) -> BinaryIO | None:
            data = store.files.get((owner_id, import_id))
            return None if data is None else BytesIO(data)

        super().__init__(source, max_bytes)
