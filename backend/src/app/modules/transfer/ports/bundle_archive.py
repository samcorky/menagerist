from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, Iterator, Mapping
    from contextlib import AbstractAsyncContextManager

    from app.modules.transfer.domain.bundle_archive import ArchivedFile, ArchiveManifest


class BundleArchive(Protocol):
    """An uploaded bundle file, open for reading: a zip with files, or plain JSON.

    Nothing in it is trusted: each method raises `InvalidBundleError` for content that
    is malformed, over a limit or not what the manifest says.
    """

    async def manifest(self) -> ArchiveManifest:
        """What files it holds; empty for a plain JSON file."""
        ...

    async def bundle(self) -> Mapping[str, Any]:
        """The bundle file's data."""
        ...

    def read(self, file: ArchivedFile) -> AsyncGenerator[bytes]:
        """Stream one file, failing if its size or checksum is not the listed one.

        The checksum is known only at the end, so check every file first.
        """
        ...


class BundleArchives(Protocol):
    """Opens the bundle files people have uploaded, each private to its owner."""

    def open(
        self, owner_id: uuid.UUID, import_id: uuid.UUID
    ) -> AbstractAsyncContextManager[BundleArchive | None]:
        """Open a stored file, or give `None` when it is gone."""
        ...


class ArchiveStream(Protocol):
    """One zip being written; each step gives the bytes that are ready to send."""

    def bundle(self, data: bytes) -> Iterator[bytes]:
        """Write the bundle file; call it first."""
        ...

    def file(
        self, file: ArchivedFile, chunks: AsyncGenerator[bytes]
    ) -> AsyncGenerator[bytes]:
        """Write one original, under its checksum."""
        ...

    def finish(self, manifest: ArchiveManifest) -> Iterator[bytes]:
        """Write the manifest and end the zip."""
        ...


class ArchiveWriter(Protocol):
    """Writes a zip that `BundleArchive` reads."""

    def start(self) -> ArchiveStream:
        """Begin a new one."""
        ...
