"""Put the pictures zipped with a CSV on the items its rows became."""

import hashlib
from dataclasses import replace
from typing import TYPE_CHECKING

import structlog

from app.modules.transfer.domain.bundle_archive import ArchivedAttachment, short_name
from app.modules.transfer.domain.item_import import RefusedFile
from app.shared_kernel.progress import Phase

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping, Sequence

    from app.modules.transfer.application.pipeline import AppliedBundle
    from app.modules.transfer.domain.table_files import PictureReport, RowFile
    from app.modules.transfer.ports.bundle_archive import TableArchive
    from app.modules.transfer.ports.targets import MediaSource, MediaTarget, SourceFile
    from app.shared_kernel.progress import ProgressReporter

logger = structlog.get_logger()

VERIFY_PHASE = Phase(
    key="verify", label="Checking the pictures", weight=2, unit="bytes"
)
_NOT_SAVED = "It could not be saved."
FILES_PHASE = Phase(key="files", label="Adding pictures and files", weight=5)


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

    def __init__(self, target: MediaTarget, source: MediaSource) -> None:
        self._target = target
        self._source = source

    async def attach(
        self,
        applied: AppliedBundle,
        archive: TableArchive,
        pictures: Sequence[RowFile],
        report: PictureReport | None,
        checksums: Mapping[str, str],
        progress: ProgressReporter,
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
        await progress.start("files", total=len(placed))
        held = await self._held({item_id for _, item_id in placed})
        added = 0
        for picture, item_id in placed:
            await progress.advance()
            reason: str | None = _NOT_SAVED
            if held is not None:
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
        return replace(applied, files_added=added, refused=tuple(refused))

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
