"""An uploaded zip is not trusted: its names, sizes and contents are all checked."""

import hashlib
import io
import json
import struct
import tracemalloc
import uuid
import zipfile
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.transfer.adapters.storage import bundle_archives
from app.modules.transfer.adapters.storage.bundle_archives import (
    LocalBundleArchives,
    open_archive,
)
from app.modules.transfer.adapters.storage.local_import_files import (
    LocalImportFileStore,
)
from app.modules.transfer.domain.bundle_archive import ArchivedFile
from app.modules.transfer.domain.errors import InvalidBundleError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from app.modules.transfer.ports.bundle_archive import BundleArchive

DATA = b"A note about the record."
SHA = hashlib.sha256(DATA).hexdigest()
FILE = ArchivedFile(sha256=SHA, size=len(DATA), content_type="text/plain")
MANIFEST: dict[str, Any] = {
    "format": "menagerist-bundle-files",
    "version": 1,
    "files": [{"sha256": SHA, "size": len(DATA), "content_type": "text/plain"}],
    "attachments": [],
}
MEMBERS = {
    "bundle.json": b"{}",
    "manifest.json": json.dumps(MANIFEST).encode(),
    f"media/{SHA}": DATA,
}


def _zip(members: dict[str, bytes], method: int = zipfile.ZIP_STORED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _open(data: bytes, max_bytes: int = 10_000) -> BundleArchive:
    return open_archive(io.BytesIO(data), max_bytes=max_bytes)


async def _all(archive: BundleArchive, file: ArchivedFile = FILE) -> bytes:
    return b"".join([chunk async for chunk in archive.read(file)])


async def test_a_good_zip_reads_back() -> None:
    """A folder entry, which some tools add, is ignored."""
    archive = _open(_zip({"media/": b"", **MEMBERS}))
    assert (await archive.manifest()).files == (FILE,)
    assert await archive.bundle() == {}
    assert await _all(archive) == DATA


@pytest.mark.parametrize(
    "name",
    [
        "../evil.txt",
        "/etc/passwd",
        "media/../../evil",
        "media/not-a-checksum",
        f"media/{SHA.upper()}",
        "readme.txt",
    ],
)
def test_an_unexpected_name_is_refused(name: str) -> None:
    """Only the names an export writes are allowed, so none can leave its folder."""
    with pytest.raises(InvalidBundleError, match="unexpected file"):
        _open(_zip({**MEMBERS, name: b"x"}))


def test_a_repeated_name_is_refused() -> None:
    """Two members with one name could be read differently by different tools."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("bundle.json", "{}")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("bundle.json", "{}")
    with pytest.raises(InvalidBundleError, match="unexpected file"):
        _open(buffer.getvalue())


def test_a_small_zip_that_unpacks_to_a_lot_is_refused() -> None:
    """The limit is on the unpacked size, before anything is unpacked."""
    bomb = _zip({"bundle.json": b"0" * 1_000_000}, zipfile.ZIP_DEFLATED)
    assert len(bomb) < 10_000
    with pytest.raises(InvalidBundleError, match="unpacks to more"):
        _open(bomb)


async def test_a_member_that_lies_about_its_size_is_refused() -> None:
    """The size in the zip's directory must be the size of what comes out."""
    data = bytearray(
        _zip({**MEMBERS, f"media/{SHA}": b"0" * 5000}, zipfile.ZIP_DEFLATED)
    )
    # Rewrite the last directory entry's uncompressed size to the listed one.
    entry = data.rindex(b"PK\x01\x02")
    struct.pack_into("<L", data, entry + 24, len(DATA))
    archive = _open(bytes(data))
    with pytest.raises(InvalidBundleError, match="damaged"):
        await _all(archive)


def test_an_unknown_packing_is_refused() -> None:
    """Only stored and deflated members are read."""
    with pytest.raises(InvalidBundleError, match="cannot read"):
        _open(_zip(MEMBERS, zipfile.ZIP_BZIP2))


def test_an_encrypted_member_is_refused() -> None:
    """There is nowhere to give a password."""
    data = bytearray(_zip(MEMBERS))
    data[data.rindex(b"PK\x01\x02") + 8] |= 0x1
    with pytest.raises(InvalidBundleError, match="cannot read"):
        _open(bytes(data))


def test_too_many_members_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reading a zip's list is bounded too."""
    monkeypatch.setattr(bundle_archives, "MAX_ARCHIVE_FILES", 0)
    with pytest.raises(InvalidBundleError, match="too many files"):
        _open(_zip(MEMBERS))


def test_a_cut_off_zip_is_damaged() -> None:
    """A download that stopped part-way has no directory at its end."""
    data = _zip(MEMBERS)
    with pytest.raises(InvalidBundleError, match="damaged"):
        _open(data[: len(data) // 2])


@pytest.mark.parametrize("missing", ["bundle.json", "manifest.json"])
async def test_any_other_zip_is_not_ours(missing: str) -> None:
    """Both descriptions must be there."""
    data = _zip({k: v for k, v in MEMBERS.items() if k != missing})
    with pytest.raises(InvalidBundleError, match="not one Menagerist exported"):
        await _open(data).bundle()


async def test_a_description_that_is_not_json_notes_which_it_was() -> None:
    """For operators: the note names the entry being read."""
    data = _zip({**MEMBERS, "bundle.json": b"not json"})
    with pytest.raises(InvalidBundleError) as raised:
        await _open(data).bundle()
    assert raised.value.__notes__ == ["read bundle.json"]


def test_a_spreadsheet_that_is_not_a_csv_says_what_to_do() -> None:
    """A zip with neither a CSV nor a manifest is most likely this."""
    with pytest.raises(InvalidBundleError, match="save it as a CSV first"):
        _open(_zip({"discs.xlsx": b"x", "photos/a.jpg": b"x"}))


async def test_the_manifest_must_match_what_is_there() -> None:
    """A file listed but absent, present but unlisted, or of another size."""
    unlisted = {**MANIFEST, "files": []}
    resized = {**MANIFEST, "files": [{**MANIFEST["files"][0], "size": 1}]}
    absent = {k: v for k, v in MEMBERS.items() if not k.startswith("media/")}
    for members in (
        absent,
        {**MEMBERS, "manifest.json": json.dumps(unlisted).encode()},
        {**MEMBERS, "manifest.json": json.dumps(resized).encode()},
    ):
        with pytest.raises(InvalidBundleError, match="damaged"):
            await _open(_zip(members)).manifest()


async def test_a_file_whose_bytes_changed_is_damaged() -> None:
    """The checksum is the file's name, so other bytes cannot pass for it."""
    archive = _open(_zip({**MEMBERS, f"media/{SHA}": DATA[::-1]}))
    with pytest.raises(InvalidBundleError, match="damaged"):
        await _all(archive)


async def test_flipped_bits_are_damaged() -> None:
    """The zip's own check fails while a member is read."""
    data = bytearray(_zip(MEMBERS))
    data[data.index(DATA)] ^= 0xFF
    data[data.index(b"{}")] ^= 0xFF
    archive = _open(bytes(data))
    with pytest.raises(InvalidBundleError, match="damaged"):
        await _all(archive)
    with pytest.raises(InvalidBundleError, match="damaged"):
        await archive.bundle()


async def test_a_file_the_zip_does_not_hold_is_damaged() -> None:
    """Asking for one is refused, not a crash."""
    other = ArchivedFile(sha256="0" * 64, size=1, content_type="text/plain")
    with pytest.raises(InvalidBundleError, match="damaged"):
        await _all(_open(_zip(MEMBERS)), other)


async def test_a_description_too_large_to_read_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two JSON files are read whole, so they have limits of their own."""
    monkeypatch.setattr(bundle_archives, "MAX_BUNDLE_BYTES", 1)
    with pytest.raises(InvalidBundleError, match="too large to read"):
        await _open(_zip(MEMBERS)).bundle()
    with pytest.raises(InvalidBundleError, match="too large to read"):
        await _open(b"{ }").bundle()


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"title,code\n", "valid JSON"), (b"[1]", "Menagerist exported")],
)
async def test_a_plain_file_must_be_a_json_object(data: bytes, message: str) -> None:
    """Whatever is not a zip is read as the plain file."""
    with pytest.raises(InvalidBundleError, match=message):
        await _open(data).bundle()


async def test_a_plain_file_holds_no_files() -> None:
    """Its manifest is empty and nothing can be read from it."""
    archive = _open(b"{}")
    assert (await archive.manifest()).files == ()
    with pytest.raises(InvalidBundleError, match="does not hold"):
        await _all(archive)


async def test_a_stored_upload_is_opened_from_disk(tmp_path: Path) -> None:
    """Read in place by its owner, and nothing when it is gone."""
    owner, import_id = uuid.uuid4(), uuid.uuid4()

    async def chunks() -> AsyncIterator[bytes]:
        yield _zip(MEMBERS)

    store = LocalImportFileStore(tmp_path)
    await store.put(owner, import_id, chunks(), max_bytes=10_000)
    archives = LocalBundleArchives(store, max_bytes=10_000)
    async with archives.open(owner, import_id) as archive:
        assert archive is not None
        assert await _all(archive) == DATA
    async with archives.open(uuid.uuid4(), import_id) as gone:
        assert gone is None
    # Closed again, or Windows would refuse this.
    await store.delete(owner, import_id)


async def test_a_description_that_lies_about_its_size_is_not_unpacked_whole() -> None:
    """A few bytes declared, a lot inside: it is read in parts and refused."""
    members = {**MEMBERS, "bundle.json": b"0" * 50_000_000}
    data = bytearray(_zip(members, zipfile.ZIP_DEFLATED))
    # The bundle is the first entry in the directory.
    struct.pack_into("<L", data, data.index(b"PK\x01\x02") + 24, 10)
    archive = _open(bytes(data), max_bytes=100_000)
    tracemalloc.start()
    try:
        with pytest.raises(InvalidBundleError, match="damaged"):
            await archive.bundle()
        assert tracemalloc.get_traced_memory()[1] < 10_000_000
    finally:
        tracemalloc.stop()


def test_a_listing_too_long_to_read_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Python reads a zip's whole listing at once, so how much is capped first."""
    monkeypatch.setattr(bundle_archives, "_MAX_READ", 60)
    with pytest.raises(InvalidBundleError, match="damaged"):
        _open(_zip(MEMBERS))


def test_a_name_that_is_not_text_is_damaged() -> None:
    """One corrupted byte in a name is a refusal, not a crash."""
    data = _zip({**MEMBERS, "caf\u00e9": b""})
    with pytest.raises(InvalidBundleError, match="damaged"):
        _open(data.replace("caf\u00e9".encode(), b"caf\xff\xfe"))


async def test_one_file_attached_many_times_counts_every_time() -> None:
    """Each attachment is stored as its own copy, so together they must fit."""
    attachment = {"sha256": SHA, "filename": "a.txt", "item": "x"}

    def archive(copies: int) -> BundleArchive:
        manifest = {**MANIFEST, "attachments": [attachment] * copies}
        listing = json.dumps(manifest).encode()
        # Room for what the zip unpacks to, which is far more than ten notes.
        limit = len(listing) + 100
        return _open(_zip({**MEMBERS, "manifest.json": listing}), max_bytes=limit)

    # The entry that lists a copy is longer than the note itself, so both would fit.
    small = await archive(10).manifest()
    assert small.attached_size == 10 * len(DATA)
    large = b"x" * 10_000
    sha256 = hashlib.sha256(large).hexdigest()
    listed = {"sha256": sha256, "size": len(large), "content_type": "text/plain"}
    manifest = {
        **MANIFEST,
        "files": [listed],
        "attachments": [{**attachment, "sha256": sha256}] * 100,
    }
    members = {
        "bundle.json": b"{}",
        "manifest.json": json.dumps(manifest).encode(),
        f"media/{sha256}": large,
    }
    with pytest.raises(InvalidBundleError, match="unpacks to more"):
        await _open(_zip(members), max_bytes=500_000).manifest()
