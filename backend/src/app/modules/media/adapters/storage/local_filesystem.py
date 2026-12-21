import asyncio
import hashlib
import os
import shutil
import uuid
from contextlib import suppress
from typing import TYPE_CHECKING

import aiofiles
import structlog

from app.modules.media.domain.errors import MediaFileTooLargeError
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.thumbnail_sizes import THUMBNAIL_SIZES
from app.modules.media.ports.media_storage import StoredFile

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator
    from datetime import datetime
    from pathlib import Path

logger = structlog.get_logger()

_CHUNK_SIZE = 64 * 1024
# The small thumbnail, then each larger one: every thumbnail an asset can have.
_THUMBNAILS: tuple[int | None, ...] = (None, *THUMBNAIL_SIZES)


# Windows refuses to replace a file another request is still reading; wait for it.
_REPLACE_ATTEMPTS = 20
_REPLACE_WAIT_SECONDS = 0.1


async def _replace(source: Path, target: Path) -> None:
    """Move `source` over `target`, retrying while the target is held open."""
    for _ in range(_REPLACE_ATTEMPTS - 1):
        try:
            await asyncio.to_thread(os.replace, str(source), str(target))
        except PermissionError:
            await asyncio.sleep(_REPLACE_WAIT_SECONDS)
        else:
            return
    await asyncio.to_thread(os.replace, str(source), str(target))


class LocalFilesystemMediaStorage:
    """Filesystem-backed media storage with sharded paths and atomic moves."""

    def __init__(self, base_path: Path) -> None:
        self._base = base_path

    @staticmethod
    def _shard(asset_id: uuid.UUID) -> str:
        """Return filesystem shard for asset_id."""
        return hashlib.sha256(asset_id.bytes).hexdigest()[:2]

    def _path(self, asset_id: uuid.UUID, status: MediaStatus) -> Path:
        """Return sharded path for asset_id in bucket status."""
        return self._base / status.value / self._shard(asset_id) / str(asset_id)

    def _thumb_path(
        self, asset_id: uuid.UUID, status: MediaStatus, size: int | None = None
    ) -> Path:
        """Return thumbnail sibling path; a larger one has its size in the name."""
        path = self._path(asset_id, status)
        if size is None:
            return path.with_suffix(".thumb")
        return path.with_name(f"{path.name}.{size}.thumb")

    async def store(
        self,
        asset_id: uuid.UUID,
        status: MediaStatus,
        stream: AsyncIterator[bytes],
        *,
        max_size: int | None = None,
    ) -> tuple[int, str]:
        """Stream data to disk, computing sha256 and byte count."""
        logger.debug("storing media file", asset_id=asset_id, status=status.value)
        path = self._path(asset_id, status)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        hasher = hashlib.sha256()
        total = 0
        try:
            async with aiofiles.open(tmp, "wb") as f:
                async for chunk in stream:
                    total += len(chunk)
                    if max_size is not None and total > max_size:
                        raise MediaFileTooLargeError(
                            f"upload exceeds the {max_size}-byte limit"
                        )
                    hasher.update(chunk)
                    await f.write(chunk)
            await _replace(tmp, path)
        except Exception:
            with suppress(FileNotFoundError):
                await asyncio.to_thread(tmp.unlink)
            raise
        return total, hasher.hexdigest()

    def retrieve(
        self, asset_id: uuid.UUID, status: MediaStatus
    ) -> AsyncGenerator[bytes]:
        """Return async generator streaming the stored file."""
        logger.debug("retrieving media file", asset_id=asset_id, status=status.value)
        return self._stream_file_at(self._path(asset_id, status))

    async def move(
        self,
        asset_id: uuid.UUID,
        from_status: MediaStatus,
        to_status: MediaStatus,
    ) -> None:
        """Atomically rename file and optional thumbnail between buckets."""
        logger.debug(
            "moving media file",
            asset_id=asset_id,
            from_status=from_status.value,
            to_status=to_status.value,
        )
        src = self._path(asset_id, from_status)
        dst = self._path(asset_id, to_status)
        await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(os.replace, str(src), str(dst))
        for size in _THUMBNAILS:
            src_thumb = self._thumb_path(asset_id, from_status, size)
            dst_thumb = self._thumb_path(asset_id, to_status, size)
            with suppress(FileNotFoundError):
                await asyncio.to_thread(os.replace, str(src_thumb), str(dst_thumb))

    async def copy(
        self, source_id: uuid.UUID, target_id: uuid.UUID, status: MediaStatus
    ) -> None:
        """Copy the file, and its thumbnail if there is one, under `target_id`."""
        logger.debug(
            "copying media file",
            source_id=source_id,
            target_id=target_id,
            status=status.value,
        )
        await self._copy_file(
            self._path(source_id, status), self._path(target_id, status)
        )
        for size in _THUMBNAILS:
            with suppress(FileNotFoundError):
                await self._copy_file(
                    self._thumb_path(source_id, status, size),
                    self._thumb_path(target_id, status, size),
                )

    @staticmethod
    async def _copy_file(src: Path, dst: Path) -> None:
        """Copy through a temporary name so a reader never sees half a file."""
        await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
        tmp = dst.parent / (dst.name + ".tmp")
        try:
            await asyncio.to_thread(shutil.copyfile, src, tmp)
            await asyncio.to_thread(os.replace, str(tmp), str(dst))
        except BaseException:
            with suppress(FileNotFoundError):
                await asyncio.to_thread(tmp.unlink)
            raise

    async def delete(self, asset_id: uuid.UUID, status: MediaStatus) -> None:
        """Remove stored file and its thumbnail sibling.

        A file that cannot be removed is logged and left, never raised: its row is
        deleted by now, so failing would only break off the caller, and the stray-file
        sweep removes it later. Windows refuses to delete a file that is being read.
        """
        logger.debug("deleting media file", asset_id=asset_id, status=status.value)
        path = self._path(asset_id, status)
        for file in (
            path,
            *(self._thumb_path(asset_id, status, size) for size in _THUMBNAILS),
            # An interrupted upload leaves its half-written file behind.
            path.with_suffix(".tmp"),
        ):
            try:
                await asyncio.to_thread(file.unlink, missing_ok=True)
            except OSError as error:
                logger.warning(
                    "media file left behind",
                    asset_id=asset_id,
                    file=file.name,
                    error=error.strerror,
                )

    async def store_thumbnail(
        self,
        asset_id: uuid.UUID,
        status: MediaStatus,
        data: bytes,
        *,
        size: int | None = None,
    ) -> None:
        """Write thumbnail bytes atomically alongside the original file."""
        logger.debug(
            "storing thumbnail",
            asset_id=asset_id,
            status=status.value,
            size_bytes=len(data),
        )
        path = self._thumb_path(asset_id, status, size)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        tmp = path.parent / (path.name + ".tmp")
        try:
            async with aiofiles.open(tmp, "wb") as f:
                await f.write(data)
            await _replace(tmp, path)
        except Exception:
            with suppress(FileNotFoundError):
                await asyncio.to_thread(tmp.unlink)
            raise

    def retrieve_thumbnail(
        self, asset_id: uuid.UUID, status: MediaStatus, *, size: int | None = None
    ) -> AsyncGenerator[bytes]:
        """Return an async generator that streams the thumbnail bytes."""
        logger.debug("retrieving thumbnail", asset_id=asset_id, status=status.value)
        return self._stream_file_at(self._thumb_path(asset_id, status, size))

    async def _stream_file_at(self, path: Path) -> AsyncGenerator[bytes]:
        async with aiofiles.open(path, "rb") as f:
            while chunk := await f.read(_CHUNK_SIZE):
                yield chunk

    async def list_files(self, *, older_than: datetime) -> AsyncIterator[StoredFile]:
        """Yield each stored asset last modified before `older_than`, once."""
        cutoff = older_than.timestamp()
        for status in MediaStatus:
            bucket = self._base / status.value
            shards = await asyncio.to_thread(_subdirectories, bucket)
            for shard in shards:
                for asset_id in await asyncio.to_thread(_old_asset_ids, shard, cutoff):
                    yield StoredFile(asset_id=asset_id, status=status)


def _subdirectories(folder: Path) -> list[Path]:
    """Return the directories inside `folder`, or none if it does not exist."""
    try:
        return sorted(entry for entry in folder.iterdir() if entry.is_dir())
    except FileNotFoundError:
        return []


def _old_asset_ids(shard: Path, cutoff: float) -> list[uuid.UUID]:
    """Return ids of assets in `shard` with a file last modified before `cutoff`.

    A file counts for its asset whether it is the original, the thumbnail or a
    half-written upload; names that are not an asset id are ignored.
    """
    found: dict[uuid.UUID, None] = {}
    for entry in shard.iterdir():
        try:
            asset_id = uuid.UUID(entry.name.partition(".")[0])
        except ValueError:
            continue
        if entry.is_file() and entry.stat().st_mtime < cutoff:
            found[asset_id] = None
    return list(found)
