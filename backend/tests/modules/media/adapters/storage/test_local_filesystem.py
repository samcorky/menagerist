import asyncio
import hashlib
import os
import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.modules.media.adapters.storage.local_filesystem import (
    LocalFilesystemMediaStorage,
)
from app.modules.media.domain.errors import MediaFileTooLargeError
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.modules.media.ports.media_storage import StoredFile
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path


async def _stream(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


def _storage(tmp_path: Path) -> LocalFilesystemMediaStorage:
    return LocalFilesystemMediaStorage(tmp_path)


def _asset() -> MediaAsset:
    return MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.bin",
        content_type="application/octet-stream",
        size=0,
        sha256="",
    )


async def test_store_writes_file_and_returns_size_and_sha256(tmp_path: Path) -> None:
    """store() persists the stream and returns correct (size, sha256)."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"hello world"

    size, sha256 = await storage.store(asset.id, MediaStatus.STAGED, _stream(data))

    assert size == len(data)
    assert sha256 == hashlib.sha256(data).hexdigest()


async def test_store_file_is_readable_at_sharded_path(tmp_path: Path) -> None:
    """store() places the file under {status}/{shard}/{asset_id}."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"test content"

    await storage.store(asset.id, MediaStatus.STAGED, _stream(data))

    shard = hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    expected = tmp_path / "staged" / shard / str(asset.id)
    assert expected.exists()
    assert expected.read_bytes() == data


async def test_store_no_tmp_file_left_on_success(tmp_path: Path) -> None:
    """store() removes the .tmp file after a successful write."""
    storage = _storage(tmp_path)
    asset = _asset()

    await storage.store(asset.id, MediaStatus.STAGED, _stream(b"x"))

    shard = tmp_path / "staged" / hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    tmp_files = list(shard.glob("*.tmp"))
    assert tmp_files == []


async def test_store_raises_and_cleans_up_when_too_large(tmp_path: Path) -> None:
    """store() raises MediaFileTooLargeError and removes the .tmp file."""
    storage = _storage(tmp_path)
    asset = _asset()

    with pytest.raises(MediaFileTooLargeError):
        await storage.store(
            asset.id, MediaStatus.STAGED, _stream(b"x" * 20), max_size=10
        )

    shard = tmp_path / "staged" / hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    # Neither the final file nor the tmp file should remain.
    assert not (shard / str(asset.id)).exists()
    tmp_files = list(shard.glob("*.tmp")) if shard.exists() else []
    assert tmp_files == []


async def test_retrieve_streams_stored_content(tmp_path: Path) -> None:
    """retrieve() yields back exactly the bytes that were stored."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"streaming content"

    await storage.store(asset.id, MediaStatus.STAGED, _stream(data))

    received = b""
    async for chunk in storage.retrieve(asset.id, MediaStatus.STAGED):
        received += chunk

    assert received == data


async def test_retrieve_works_in_chunks(tmp_path: Path) -> None:
    """retrieve() handles content larger than the internal chunk size."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"z" * (128 * 1024)  # 128 KiB - larger than the 64 KiB chunk size

    await storage.store(asset.id, MediaStatus.STAGED, _stream(data))

    received = b""
    async for chunk in storage.retrieve(asset.id, MediaStatus.STAGED):
        received += chunk

    assert received == data


async def test_move_relocates_file_between_buckets(tmp_path: Path) -> None:
    """move() puts the file in the destination bucket and removes it from source."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"moving"

    await storage.store(asset.id, MediaStatus.STAGED, _stream(data))
    await storage.move(asset.id, MediaStatus.STAGED, MediaStatus.ATTACHED)

    shard = hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    src = tmp_path / "staged" / shard / str(asset.id)
    dst = tmp_path / "attached" / shard / str(asset.id)
    assert not src.exists()
    assert dst.exists()
    assert dst.read_bytes() == data


async def test_move_content_survives_intact(tmp_path: Path) -> None:
    """retrieve() after move() returns the original bytes unchanged."""
    storage = _storage(tmp_path)
    asset = _asset()
    data = b"survive the move"

    await storage.store(asset.id, MediaStatus.STAGED, _stream(data))
    await storage.move(asset.id, MediaStatus.STAGED, MediaStatus.ATTACHED)

    received = b""
    async for chunk in storage.retrieve(asset.id, MediaStatus.ATTACHED):
        received += chunk

    assert received == data


async def test_delete_removes_stored_file(tmp_path: Path) -> None:
    """delete() removes the file from disk."""
    storage = _storage(tmp_path)
    asset = _asset()

    await storage.store(asset.id, MediaStatus.STAGED, _stream(b"gone"))
    shard = hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    path = tmp_path / "staged" / shard / str(asset.id)
    assert path.exists()

    await storage.delete(asset.id, MediaStatus.STAGED)

    assert not path.exists()


async def test_delete_is_idempotent_for_missing_file(tmp_path: Path) -> None:
    """delete() does not raise if the file is already absent."""
    storage = _storage(tmp_path)
    asset = _asset()

    await storage.delete(asset.id, MediaStatus.STAGED)  # should not raise


async def test_store_multipart_stream_concatenates_chunks(tmp_path: Path) -> None:
    """store() correctly concatenates multiple stream chunks."""
    storage = _storage(tmp_path)
    asset = _asset()
    parts = [b"part1-", b"part2-", b"part3"]
    data = b"".join(parts)

    size, sha256 = await storage.store(asset.id, MediaStatus.STAGED, _stream(*parts))

    assert size == len(data)
    assert sha256 == hashlib.sha256(data).hexdigest()
    shard = hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    path = tmp_path / "staged" / shard / str(asset.id)
    assert path.read_bytes() == data


def _age(path: Path, hours: int) -> None:
    """Backdate a file's modification time."""
    stamp = (datetime.now(UTC) - timedelta(hours=hours)).timestamp()
    os.utime(path, (stamp, stamp))


async def test_list_files_yields_only_files_older_than_the_cutoff(
    tmp_path: Path,
) -> None:
    """A fresh upload is never offered, so an in-flight one cannot be mistaken."""
    storage = _storage(tmp_path)
    old, fresh = _asset(), _asset()
    await storage.store(old.id, MediaStatus.STAGED, _stream(b"old"))
    await storage.store(fresh.id, MediaStatus.ORPHANED, _stream(b"new"))
    shard = hashlib.sha256(old.id.bytes).hexdigest()[:2]
    _age(tmp_path / "staged" / shard / str(old.id), hours=48)

    found = [
        item
        async for item in storage.list_files(
            older_than=datetime.now(UTC) - timedelta(hours=24)
        )
    ]

    assert found == [StoredFile(asset_id=old.id, status=MediaStatus.STAGED)]


async def test_list_files_reports_each_asset_once_and_finds_leftover_uploads(
    tmp_path: Path,
) -> None:
    """A thumbnail does not double-count, and an interrupted upload is found."""
    storage = _storage(tmp_path)
    with_thumb, interrupted = _asset(), _asset()
    await storage.store(with_thumb.id, MediaStatus.ATTACHED, _stream(b"x"))
    await storage.store_thumbnail(with_thumb.id, MediaStatus.ATTACHED, b"t")
    shard = hashlib.sha256(interrupted.id.bytes).hexdigest()[:2]
    shard_dir = tmp_path / "staged" / shard
    shard_dir.mkdir(parents=True)
    (shard_dir / f"{interrupted.id}.tmp").write_bytes(b"half")
    for path in tmp_path.rglob("*"):
        if path.is_file():
            _age(path, hours=48)

    found = {
        (item.asset_id, item.status)
        async for item in storage.list_files(
            older_than=datetime.now(UTC) - timedelta(hours=24)
        )
    }

    assert found == {
        (with_thumb.id, MediaStatus.ATTACHED),
        (interrupted.id, MediaStatus.STAGED),
    }


async def test_list_files_ignores_unrelated_names_and_an_empty_store(
    tmp_path: Path,
) -> None:
    """Only files named for an asset are offered for removal."""
    storage = _storage(tmp_path)
    assert [
        item async for item in storage.list_files(older_than=datetime.now(UTC))
    ] == []
    folder = tmp_path / "staged" / "ab"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("keep me")
    _age(folder / "notes.txt", hours=99)

    assert [
        item async for item in storage.list_files(older_than=datetime.now(UTC))
    ] == []


async def test_delete_also_removes_a_leftover_upload(tmp_path: Path) -> None:
    """Deleting an asset clears the half-written file an interrupted upload left."""
    storage = _storage(tmp_path)
    asset = _asset()
    shard = hashlib.sha256(asset.id.bytes).hexdigest()[:2]
    shard_dir = tmp_path / "staged" / shard
    shard_dir.mkdir(parents=True)
    leftover = shard_dir / f"{asset.id}.tmp"
    leftover.write_bytes(b"half")

    await storage.delete(asset.id, MediaStatus.STAGED)

    assert not leftover.exists()


async def _read(storage: LocalFilesystemMediaStorage, asset: MediaAsset) -> bytes:
    return b"".join([c async for c in storage.retrieve(asset.id, MediaStatus.ATTACHED)])


async def test_copy_makes_an_independent_file_and_thumbnail(tmp_path: Path) -> None:
    """copy() writes both under a new id; deleting one keeps the other."""
    storage = _storage(tmp_path)
    source, target = _asset(), _asset()
    await storage.store(source.id, MediaStatus.ATTACHED, _stream(b"photo bytes"))
    await storage.store_thumbnail(source.id, MediaStatus.ATTACHED, b"thumb bytes")

    await storage.copy(source.id, target.id, MediaStatus.ATTACHED)

    assert await _read(storage, target) == b"photo bytes"
    thumb = b"".join(
        [c async for c in storage.retrieve_thumbnail(target.id, MediaStatus.ATTACHED)]
    )
    assert thumb == b"thumb bytes"
    await storage.delete(target.id, MediaStatus.ATTACHED)
    assert await _read(storage, source) == b"photo bytes"
    assert not list(tmp_path.rglob("*.tmp"))


async def test_copy_without_a_thumbnail_copies_just_the_file(tmp_path: Path) -> None:
    """A file with no thumbnail copies without error."""
    storage = _storage(tmp_path)
    source, target = _asset(), _asset()
    await storage.store(source.id, MediaStatus.ATTACHED, _stream(b"plain"))

    await storage.copy(source.id, target.id, MediaStatus.ATTACHED)

    assert await _read(storage, target) == b"plain"


async def test_copy_of_a_missing_file_fails_and_leaves_nothing_behind(
    tmp_path: Path,
) -> None:
    """A source that is not on disk raises and leaves no temporary file."""
    storage = _storage(tmp_path)
    source, target = _asset(), _asset()

    with pytest.raises(FileNotFoundError):
        await storage.copy(source.id, target.id, MediaStatus.ATTACHED)

    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


async def test_list_files_ignores_avatars_directory(tmp_path: Path) -> None:
    """Account pictures share the media folder but are never offered for clean-up."""
    storage = _storage(tmp_path)
    pictures = tmp_path / "avatars" / str(SYSTEM_ACTOR.id)
    pictures.mkdir(parents=True)
    old = pictures / "0123456789abcdef-64.webp"
    old.write_bytes(b"x")
    os.utime(old, (0, 0))

    found = [
        item
        async for item in storage.list_files(
            older_than=datetime.now(UTC) + timedelta(days=1)
        )
    ]

    assert found == []


async def test_a_file_that_cannot_be_deleted_is_left_without_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses to delete a file being read (#562); the rest still goes.

    The row is already deleted by then, and the stray-file sweep removes what is left.
    """
    storage = _storage(tmp_path)
    asset = _asset()
    await storage.store(asset.id, MediaStatus.ATTACHED, _stream(b"original"))
    await storage.store_thumbnail(asset.id, MediaStatus.ATTACHED, b"thumb")
    unlink = pathlib.Path.unlink

    def in_use(self: pathlib.Path, missing_ok: bool = False) -> None:
        if self.name.endswith(".thumb"):
            raise PermissionError(32, "in use by another process")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(pathlib.Path, "unlink", in_use)

    await storage.delete(asset.id, MediaStatus.ATTACHED)

    left = [path.name for path in tmp_path.rglob("*") if path.is_file()]
    assert left == [f"{asset.id}.thumb"]


@pytest.mark.parametrize("busy", [2, 100])
async def test_replacing_a_file_still_being_read_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, busy: int
) -> None:
    """Windows refuses while a reader has it open; give up only if it never lets go."""
    storage = LocalFilesystemMediaStorage(tmp_path)
    asset_id = uuid.uuid7()
    replace = os.replace
    calls = 0

    def held(source: str, target: str) -> None:
        nonlocal calls
        calls += 1
        if calls <= busy:
            raise PermissionError
        replace(source, target)

    async def at_once(_: float) -> None:
        return

    async def chunks() -> AsyncIterator[bytes]:
        yield b"data"

    monkeypatch.setattr(os, "replace", held)
    monkeypatch.setattr(asyncio, "sleep", at_once)

    if busy > 20:
        with pytest.raises(PermissionError):
            await storage.store(asset_id, MediaStatus.STAGED, chunks())
    else:
        assert (await storage.store(asset_id, MediaStatus.STAGED, chunks()))[0] == 4


async def test_larger_thumbnails_move_copy_and_go_with_their_asset(
    tmp_path: Path,
) -> None:
    """Each larger thumbnail follows the file between buckets, copies and deletes."""
    storage = _storage(tmp_path)
    source, target = _asset(), _asset()
    await storage.store(source.id, MediaStatus.STAGED, _stream(b"photo"))
    await storage.store_thumbnail(source.id, MediaStatus.STAGED, b"small")
    await storage.store_thumbnail(source.id, MediaStatus.STAGED, b"medium", size=640)
    await storage.store_thumbnail(source.id, MediaStatus.STAGED, b"large", size=1280)

    await storage.move(source.id, MediaStatus.STAGED, MediaStatus.ATTACHED)
    await storage.copy(source.id, target.id, MediaStatus.ATTACHED)

    async def read(asset: MediaAsset, size: int | None) -> bytes:
        stream = storage.retrieve_thumbnail(asset.id, MediaStatus.ATTACHED, size=size)
        return b"".join([c async for c in stream])

    assert [await read(a, s) for a in (source, target) for s in (None, 640, 1280)] == [
        b"small",
        b"medium",
        b"large",
    ] * 2
    await storage.delete(source.id, MediaStatus.ATTACHED)
    left = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    assert left == sorted(
        [
            str(target.id),
            f"{target.id}.thumb",
            f"{target.id}.640.thumb",
            f"{target.id}.1280.thumb",
        ]
    )
