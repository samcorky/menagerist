"""A zip of a CSV and its pictures may use any names, but is still checked."""

import io
import uuid
import zipfile
from typing import TYPE_CHECKING

import pytest

from app.modules.transfer.adapters.storage import bundle_archives, table_archives
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.local_import_files import (
    LocalImportFileStore,
)
from app.modules.transfer.adapters.storage.table_archives import (
    InMemoryTableArchives,
    LocalTableArchives,
    ZipTableArchive,
)
from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.table_files import TableFile

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

OWNER = uuid.UUID(int=0xA1)
FILE_ID = uuid.UUID(int=0xF1)
CSV = b"title,cover\nAlien,sleeve.jpg\n"


def _zip(members: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _open(data: bytes, max_bytes: int = 10_000) -> ZipTableArchive:
    return ZipTableArchive(io.BytesIO(data), max_bytes=max_bytes)


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def test_the_csv_and_its_files_are_read() -> None:
    """Folders and what a computer adds by itself are left out."""
    archive = _open(
        _zip(
            {
                "Discs/": b"",
                "Discs/list.CSV": CSV,
                "Discs/photos/sleeve.jpg": b"picture",
                "Discs/.DS_Store": b"x",
                "Discs/Thumbs.db": b"x",
                "__MACOSX/Discs/._list.csv": b"x",
                "Discs/._list.csv": b"x",
            }
        )
    )
    assert await archive.table() == CSV
    files = await archive.files()
    assert files == (TableFile(name="Discs/photos/sleeve.jpg", size=7),)
    assert b"".join([chunk async for chunk in archive.read(files[0])]) == b"picture"


@pytest.mark.parametrize(
    ("members", "message"),
    [
        ({"a.jpg": b"x"}, r"one CSV beside its pictures\."),
        ({"a.csv": CSV, "b.csv": CSV}, "not 2"),
    ],
)
def test_there_must_be_one_csv(members: dict[str, bytes], message: str) -> None:
    """With two there is no telling which one is meant."""
    with pytest.raises(InvalidImportFileError, match=message):
        _open(_zip(members))


def test_what_it_unpacks_to_is_limited() -> None:
    """A small upload cannot fill the disk."""
    with pytest.raises(InvalidImportFileError, match="MB"):
        _open(_zip({"a.csv": CSV, "b.jpg": b"0" * 20_000}))


def test_what_a_computer_adds_does_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Mac can double the number of files, and none of its own are read."""
    monkeypatch.setattr(bundle_archives, "MAX_ARCHIVE_FILES", 0)
    twins = {f"__MACOSX/._{n}.jpg": b"0" * 5000 for n in range(5)}
    _open(_zip({"a.csv": CSV, "b.jpg": b"x", **twins}))
    with pytest.raises(InvalidImportFileError, match="too many files"):
        _open(_zip({"a.csv": CSV, "b.jpg": b"x", "c.jpg": b"x"}))


async def test_the_csv_keeps_its_own_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zipping it is not a way round the limit."""
    monkeypatch.setattr(table_archives, "MAX_IMPORT_BYTES", 10)
    with pytest.raises(InvalidImportFileError, match="MB limit"):
        await _open(_zip({"a.csv": CSV})).table()


async def test_a_damaged_file_is_named() -> None:
    """The person can then zip that one again."""
    data = _zip({"a.csv": CSV, "b.jpg": b"picture"}, zipfile.ZIP_STORED)
    archive = _open(data.replace(b"picture", b"picturf"))
    (file,) = await archive.files()
    with pytest.raises(InvalidImportFileError, match=r"'b\.jpg' in the zip is damaged"):
        _ = [chunk async for chunk in archive.read(file)]


@pytest.mark.parametrize("raw", ["Café.jpg".encode(), b"Caf\x82.jpg"])
async def test_an_accent_is_read_from_a_mac_or_an_old_zip(raw: bytes) -> None:
    """Neither says how its names are written: one is UTF-8, the other a code page."""
    placeholder = "x" * len(raw)
    data = _zip({"a.csv": CSV, placeholder: b"p"}).replace(placeholder.encode(), raw)
    assert [file.name for file in await _open(data).files()] == ["Café.jpg"]


async def test_an_accent_marked_as_utf8_is_kept() -> None:
    """Most tools do say how the name is written."""
    (file,) = await _open(_zip({"a.csv": CSV, "Café.jpg": b"p"})).files()
    assert file.name == "Café.jpg"


@pytest.mark.parametrize(
    ("data", "holds"),
    [
        (_zip({"x/a.csv": CSV}), True),
        (_zip({"a.jpg": b"x"}), False),
        (_zip({"manifest.json": b"{}", "bundle.json": b"{}", "a.csv": CSV}), False),
        (b"PK\x03\x04 not a zip", False),
    ],
)
async def test_telling_a_csv_zip_from_an_export(data: bytes, *, holds: bool) -> None:
    """The type sent with both is the same, so the names decide."""
    store = InMemoryImportFileStore()
    store.files[OWNER, FILE_ID] = data
    assert await InMemoryTableArchives(store).holds_table(OWNER, FILE_ID) is holds


async def test_stored_zips_are_opened_and_closed(tmp_path: Path) -> None:
    """The disk store reads as the in-memory one does; a missing file is `None`."""
    local = LocalImportFileStore(tmp_path)
    archives = LocalTableArchives(local, max_bytes=10_000)
    assert not await archives.holds_table(OWNER, FILE_ID)
    async with archives.open(OWNER, FILE_ID) as archive:
        assert archive is None
    await local.put(OWNER, FILE_ID, _chunks(_zip({"a.csv": CSV})), max_bytes=10_000)
    assert await archives.holds_table(OWNER, FILE_ID)
    async with archives.open(OWNER, FILE_ID) as archive:
        assert archive is not None
        assert await archive.table() == CSV
    # Windows refuses to remove a file that is still open.
    await local.delete(OWNER, FILE_ID)


async def test_a_missing_file_in_memory_is_none() -> None:
    """As on disk."""
    archives = InMemoryTableArchives(InMemoryImportFileStore())
    async with archives.open(OWNER, FILE_ID) as archive:
        assert archive is None
