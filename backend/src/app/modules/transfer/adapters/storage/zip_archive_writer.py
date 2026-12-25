"""Writes an export's zip as it is sent, so it is never stored or held whole."""

import json
import zipfile
from datetime import UTC, datetime
from typing import TYPE_CHECKING, BinaryIO, cast

from app.modules.transfer.domain.bundle_archive import (
    BUNDLE_MEMBER,
    MANIFEST_MEMBER,
    manifest_to_data,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterator

    from app.modules.transfer.domain.bundle_archive import ArchivedFile, ArchiveManifest


class _Outbox:
    """A file `zipfile` can only write forwards to, emptied after each write."""

    def __init__(self) -> None:
        self._waiting: list[bytes] = []

    def write(self, data: bytes) -> int:
        """Keep the bytes until they are taken."""
        self._waiting.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        """Nothing is buffered below this."""

    def take(self) -> Iterator[bytes]:
        """Hand over what has been written since the last time."""
        ready = b"".join(self._waiting)
        self._waiting.clear()
        if ready:
            yield ready


class ZipArchiveStream:
    """One zip: the JSON is compressed, the originals mostly already are."""

    def __init__(self) -> None:
        self._out = _Outbox()
        self._zip = zipfile.ZipFile(cast("BinaryIO", self._out), "w")
        self._made = datetime.now(UTC).timetuple()[:6]

    def _entry(self, name: str, size: int, method: int) -> zipfile.ZipInfo:
        info = zipfile.ZipInfo(name, date_time=self._made)
        info.compress_type = method
        # Known in advance, so `zipfile` can tell whether it needs the large format.
        info.file_size = size
        return info

    def _json(self, name: str, data: bytes) -> Iterator[bytes]:
        info = self._entry(name, len(data), zipfile.ZIP_DEFLATED)
        self._zip.writestr(info, data)
        yield from self._out.take()

    def bundle(self, data: bytes) -> Iterator[bytes]:
        """Write the bundle file."""
        yield from self._json(BUNDLE_MEMBER, data)

    async def file(
        self, file: ArchivedFile, chunks: AsyncGenerator[bytes]
    ) -> AsyncGenerator[bytes]:
        """Write one original a chunk at a time."""
        info = self._entry(file.member, file.size, zipfile.ZIP_STORED)
        with self._zip.open(info, "w") as member:
            async for chunk in chunks:
                member.write(chunk)
                for ready in self._out.take():
                    yield ready
        for ready in self._out.take():
            yield ready

    def finish(self, manifest: ArchiveManifest) -> Iterator[bytes]:
        """Write the manifest, then the zip's own listing."""
        data = json.dumps(manifest_to_data(manifest), ensure_ascii=False).encode()
        yield from self._json(MANIFEST_MEMBER, data)
        self._zip.close()
        yield from self._out.take()


class ZipArchiveWriter:
    """`ArchiveWriter` with the standard library's `zipfile`."""

    def start(self) -> ZipArchiveStream:
        """Begin a new zip."""
        return ZipArchiveStream()
