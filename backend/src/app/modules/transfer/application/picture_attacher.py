"""Put the pictures zipped with a CSV, or at its web addresses, on its rows' items."""

import hashlib
from dataclasses import replace
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import structlog

from app.modules.transfer.domain.bundle_archive import ArchivedAttachment, short_name
from app.modules.transfer.domain.item_import import RefusedFile
from app.shared_kernel.progress import Phase

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator, Mapping, Sequence

    from app.modules.transfer.application.pipeline import AppliedBundle
    from app.modules.transfer.domain.table_files import PictureReport, RowFile, RowLink
    from app.modules.transfer.ports.bundle_archive import TableArchive
    from app.modules.transfer.ports.targets import MediaSource, MediaTarget, SourceFile
    from app.modules.transfer.ports.web_files import WebFile, WebFiles
    from app.shared_kernel.progress import ProgressReporter

logger = structlog.get_logger()

VERIFY_PHASE = Phase(
    key="verify", label="Checking the pictures", weight=2, unit="bytes"
)
_NOT_SAVED = "It could not be saved."
FILES_PHASE = Phase(key="files", label="Adding pictures and files", weight=5)
_NOT_A_PICTURE = "a cover has to be a picture"
# Fetched files kept to give again to another row naming the same address. Past
# this, a repeated address is fetched again rather than held.
_KEEP_FETCHED: Final = 32 * 1024 * 1024


async def check_files(
    archive: TableArchive, pictures: Sequence[RowFile], progress: ProgressReporter
) -> dict[str, str]:
    """Read every file a row names through once, and return each one's checksum.

    Raises:
        InvalidImportFileError: one is damaged.
    """
    files = {picture.file.name: picture.file for picture in pictures}
    await progress.start("verify", total=sum(file.size for file in files.values()))
    checksums: dict[str, str] = {}
    for name, file in files.items():
        digest = hashlib.sha256()
        async for chunk in archive.read(file):
            digest.update(chunk)
            await progress.advance(len(chunk))
        checksums[name] = digest.hexdigest()
    return checksums


class PictureAttacher:
    """Attaches each row's files as the person's own uploads.

    An item that was there before keeps its cover, and is not given a file it has. One
    file that is refused or cannot be saved is reported, and the rest go on: the items
    are in by now, so failing would only invite running it all again.
    """

    def __init__(
        self,
        target: MediaTarget,
        source: MediaSource,
        web: WebFiles | None = None,
    ) -> None:
        """Initialise with where files go, what is there, and how to fetch addresses.

        Without `web` an import does not fetch web addresses at all.
        """
        self._target = target
        self._source = source
        self._web = web

    @property
    def fetches_links(self) -> bool:
        """Whether a cell's web address is fetched."""
        return self._web is not None

    async def attach(
        self,
        applied: AppliedBundle,
        archive: TableArchive | None,
        pictures: Sequence[RowFile],
        report: PictureReport | None,
        checksums: Mapping[str, str],
        progress: ProgressReporter,
        links: Sequence[RowLink] = (),
    ) -> AppliedBundle:
        """Attach the files, and add what came of it to `applied`."""
        # Named by a row but not usable, which the preview said already.
        refused = [
            RefusedFile(
                filename=p.name, reason=f"Row {p.row}, {p.column}: {p.message}."
            )
            for p in (() if report is None else report.problems)
        ]
        # A row left out has no item, and the plan said why.
        placed = [
            (picture, applied.item_ids[picture.ref])
            for picture in pictures
            if picture.ref in applied.item_ids
        ]
        fetching = [
            (link, applied.item_ids[link.ref])
            for link in links
            if link.ref in applied.item_ids
        ]
        await progress.start("files", total=len(placed) + len(fetching))
        held = await self._held(
            {item_id for _, item_id in placed} | {item_id for _, item_id in fetching}
        )
        added = 0
        for picture, item_id in placed:
            await progress.advance()
            reason: str | None = _NOT_SAVED
            if held is not None and archive is not None:
                try:
                    new, reason = await self._place(
                        archive,
                        picture,
                        item_id,
                        held.get(item_id, []),
                        checksums[picture.file.name],
                    )
                    added += new
                except Exception:
                    logger.exception("picture not attached", row=picture.row)
            if reason is not None:
                refused.append(
                    RefusedFile(filename=picture.file.filename, reason=reason)
                )
        linked, left_out = await self._attach_links(fetching, held, progress)
        return replace(
            applied,
            files_added=added + linked,
            refused=(*refused, *left_out),
        )

    async def _attach_links(
        self,
        fetching: Sequence[tuple[RowLink, uuid.UUID]],
        held: Mapping[uuid.UUID, list[SourceFile]] | None,
        progress: ProgressReporter,
    ) -> tuple[int, list[RefusedFile]]:
        """Fetch and attach each address; say how many went on and what did not."""
        fetched = _Fetched()
        added = 0
        refused: list[RefusedFile] = []
        for link, item_id in fetching:
            await progress.advance()
            reason: str | None = "it could not be saved"
            if held is not None and self._web is not None:
                try:
                    got = await fetched.get(self._web, link.url)
                    new, reason = await self._place_link(
                        link, item_id, held.get(item_id, []), got
                    )
                    added += new
                except Exception:
                    logger.exception("linked file not attached", row=link.row)
            if reason is not None:
                refused.append(
                    RefusedFile(
                        filename=_shown(link.url),
                        reason=f"Row {link.row}, {link.column}: {reason}.",
                    )
                )
        return added, refused

    async def _place_link(
        self,
        link: RowLink,
        item_id: uuid.UUID,
        held: Sequence[SourceFile],
        got: WebFile | str,
    ) -> tuple[bool, str | None]:
        """Attach a fetched file unless the item has it where the row puts it."""
        if isinstance(got, str):
            return False, got
        if link.cover and not got.content_type.startswith("image/"):
            return False, _NOT_A_PICTURE
        cover = link.cover and not any(file.cover for file in held)
        same = [
            file for file in held if file.sha256 == hashlib.sha256(got.body).hexdigest()
        ]
        alike = [file for file in held if file.size == len(got.body)]
        if not same and alike:
            clean = await self._target.checksum_without_location(_once(got.body))
            same = [file for file in alike if file.sha256 == clean]
        there = [file for file in same if link.field_key in {None, file.field_key}]
        if there:
            return False, await self._target.make_cover(there[0]) if cover else None
        reason = await self._target.attach(
            ArchivedAttachment(
                sha256="",
                filename=got.filename,
                item_ref=link.ref,
                cover=cover,
                field_key=link.field_key,
            ),
            content_type=got.content_type,
            entity_id=item_id,
            chunks=_once(got.body),
        )
        return reason is None, reason

    async def _held(
        self, item_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, list[SourceFile]] | None:
        """The files already on each item, or `None` when that cannot be read.

        Then no picture is added, as it could be there already.
        """
        if not item_ids:
            return {}
        try:
            files = await self._source.list_files(
                item_ids=list(item_ids), connection_ids=[]
            )
        except Exception:
            logger.exception("files on imported items not read")
            return None
        found: dict[uuid.UUID, list[SourceFile]] = {}
        for file in files:
            found.setdefault(file.entity_id, []).append(file)
        return found

    async def _place(
        self,
        archive: TableArchive,
        picture: RowFile,
        item_id: uuid.UUID,
        held: Sequence[SourceFile],
        sha256: str,
    ) -> tuple[bool, str | None]:
        """Attach a file unless the item has it where the row puts it.

        Returns whether it was added, and why it was left out if it was refused.
        """
        cover = picture.cover and not any(file.cover for file in held)
        there = [
            file
            for file in await self._same(archive, picture, held, sha256)
            if picture.field_key in {None, file.field_key}
        ]
        if there:
            return False, await self._target.make_cover(there[0]) if cover else None
        reason = await self._add(archive, picture, item_id, cover=cover)
        return reason is None, reason

    async def _same(
        self,
        archive: TableArchive,
        picture: RowFile,
        held: Sequence[SourceFile],
        sha256: str,
    ) -> list[SourceFile]:
        """The files on the item that are this one.

        One stored without its position has another checksum but the same size, so only
        then is the picture read again to see what it would be stored as.
        """
        same = [file for file in held if file.sha256 == sha256]
        alike = [file for file in held if file.size == picture.file.size]
        if same or not alike:
            return same
        clean = await self._target.checksum_without_location(archive.read(picture.file))
        return [file for file in alike if file.sha256 == clean]

    async def _add(
        self,
        archive: TableArchive,
        picture: RowFile,
        item_id: uuid.UUID,
        *,
        cover: bool,
    ) -> str | None:
        """Attach one file, or return why it was left out."""
        filename = short_name(picture.file.filename)
        return await self._target.attach(
            ArchivedAttachment(
                sha256="",
                filename=filename,
                item_ref=picture.ref,
                cover=cover,
                field_key=picture.field_key,
            ),
            content_type=picture.file.content_type,
            entity_id=item_id,
            chunks=archive.read(picture.file),
        )


class _Fetched:
    """Each address fetched once, while what is held stays small."""

    def __init__(self) -> None:
        self._got: dict[str, WebFile | str] = {}
        self._held = 0

    async def get(self, web: WebFiles, url: str) -> WebFile | str:
        """The file at `url`, from an earlier row if it was kept."""
        if url in self._got:
            return self._got[url]
        got = await web.fetch(url)
        size = 0 if isinstance(got, str) else len(got.body)
        if self._held + size <= _KEEP_FETCHED:
            self._got[url] = got
            self._held += size
        return got


async def _once(body: bytes) -> AsyncGenerator[bytes]:
    """The bytes as the one chunk of a stream."""
    yield body


def _shown(url: str) -> str:
    """An address as the result lists it: no query, so no key in it is shown."""
    parts = urlsplit(url)
    return f"{parts.netloc}{parts.path}"[:200] or url[:200]
