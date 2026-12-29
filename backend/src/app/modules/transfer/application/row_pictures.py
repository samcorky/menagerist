"""Match a CSV's columns of file names to the files zipped with it."""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.table_files import (
    COVER_TARGET,
    FILES_TARGET,
    MEDIA_KIND,
    FileIndex,
    PictureProblem,
    PictureReport,
    RowFile,
    RowLink,
    TableFile,
    is_web_address,
)
from app.shared_kernel.field_names import plain

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from app.modules.transfer.application.csv_rows import CsvTable
    from app.modules.transfer.domain.tabular import ColumnMapping, FieldSpec

_NEEDS_ZIP = "Zip the CSV together with its pictures to use a column of file names."
_NO_ZIP = "it is not a web address, and no files were zipped with the CSV"
_ALIASES = {
    COVER_TARGET: frozenset({"cover", "picture", "photo", "image"}),
    FILES_TARGET: frozenset({"pictures", "photos", "images", "files", "attachments"}),
}
_TITLES = {COVER_TARGET: "Cover", FILES_TARGET: "Pictures and files"}


@dataclass(frozen=True, kw_only=True)
class PictureColumn:
    """A column of file names: one cover, or several for the item or one of its sets."""

    index: int
    title: str
    cover: bool = False
    field_key: str | None = None


def with_picture_fields(
    fields: Sequence[FieldSpec], *, has_files: bool
) -> list[FieldSpec]:
    """The fields, with sets of pictures open to a column only when files came too."""
    reason = None if has_files else _NEEDS_ZIP
    return [
        replace(field, importable=has_files, reason=reason)
        if field.kind == MEDIA_KIND
        else field
        for field in fields
    ]


def suggest_pictures(
    suggested: Sequence[ColumnMapping], fields: Sequence[FieldSpec], *, has_files: bool
) -> list[ColumnMapping]:
    """Offer columns named for pictures, once each, or none without files."""
    sets = {field.key for field in fields if field.kind == MEDIA_KIND}
    if not has_files:
        return [
            replace(entry, target=None) if entry.target in sets else entry
            for entry in suggested
        ]
    used: set[str] = set()
    offered: list[ColumnMapping] = []
    for entry in suggested:
        target = entry.target or next(
            (t for t, names in _ALIASES.items() if plain(entry.column) in names), None
        )
        if entry.target is None and target in used:
            target = None
        if target is not None:
            used.add(target)
        offered.append(replace(entry, target=target))
    return offered


def split_mapping(
    headers: Sequence[str],
    mapping: Sequence[ColumnMapping],
    fields: Sequence[FieldSpec],
    *,
    has_files: bool,
) -> tuple[list[PictureColumn], list[ColumnMapping]]:
    """Take the columns of file names out of the mapping; the rest hold values.

    Raises:
        InvalidImportFileError: one is not in the file or mapped twice, or there is no
            zip for its names to be in.
    """
    sets = {field.key: field.title for field in fields if field.kind == MEDIA_KIND}
    columns: list[PictureColumn] = []
    rest: list[ColumnMapping] = []
    used: set[str] = set()
    for entry in mapping:
        target = entry.target
        if target is None or (target not in _TITLES and target not in sets):
            rest.append(entry)
            continue
        title = _TITLES.get(target) or sets[target]
        if not has_files:
            raise InvalidImportFileError(_NEEDS_ZIP)
        if entry.extra is not None:
            raise InvalidImportFileError(
                f"'{entry.column}' goes to either a field or kept as an extra "
                + "detail, not both."
            )
        if entry.column not in headers:
            raise InvalidImportFileError(f"The file has no column '{entry.column}'.")
        if target in used:
            raise InvalidImportFileError(f"'{title}' is mapped more than once.")
        used.add(target)
        columns.append(
            PictureColumn(
                index=headers.index(entry.column),
                title=title,
                cover=target == COVER_TARGET,
                field_key=target if target in sets else None,
            )
        )
    return columns, rest


def find_pictures(
    table: CsvTable,
    columns: Sequence[PictureColumn],
    files: Sequence[TableFile] | None,
    list_separator: str,
    skip: Collection[int] = (),
    *,
    fetch_links: bool = False,
) -> tuple[list[RowFile], list[RowLink], PictureReport]:
    """Find the file each cell names, and sum up what was found and what was not.

    `files` is None when nothing was zipped with the CSV. With `fetch_links` a cell's
    web address is a file to fetch; otherwise it is reported as not usable. The rows
    numbered in `skip` are not imported, so what they name is not read.
    """
    index = FileIndex(files or ())
    found: list[RowFile] = []
    links: list[RowLink] = []
    problems: list[PictureProblem] = []

    for number, cells in zip(table.numbers, table.rows, strict=True):
        if number in skip:
            continue
        row = _Row(number)
        for column in columns:
            cell = cells[column.index]
            _take(
                row,
                column,
                cell,
                _named(cell, index, list_separator),
                index,
                fetch_links=fetch_links,
                zipped=files is not None,
            )
        found.extend(row.files)
        links.extend(row.links)
        problems.extend(row.problems)
    used = {row_file.file.name for row_file in found}
    return (
        found,
        links,
        PictureReport(
            files=len(found),
            files_size=sum(row_file.file.size for row_file in found),
            unused=sum(1 for file in files or () if file.name not in used),
            problems=tuple(problems),
            links=len(links),
        ),
    )


def _take(
    row: _Row,
    column: PictureColumn,
    cell: str,
    named: list[tuple[str, TableFile | str]],
    index: FileIndex,
    *,
    fetch_links: bool,
    zipped: bool,
) -> None:
    """Take what one cell names into its row, or note why it cannot be used."""

    def usable(name: str, match: TableFile | str) -> bool:
        return not isinstance(match, str) or (fetch_links and is_web_address(name))

    if column.cover and len(named) > 1:
        whole = cell.strip()
        several = any(usable(name, match) for name, match in named)
        reason = "a cover is one picture" if several else index.find(whole)
        row.problem(column, whole, str(reason))
        return
    for name, match in named:
        if not isinstance(match, str):
            if column.cover and not match.content_type.startswith("image/"):
                row.problem(column, name, "a cover has to be a picture")
            else:
                row.add(match, column)
        elif usable(name, match):
            row.link(name.strip(), column)
        else:
            row.problem(column, name, match if zipped else _NO_ZIP)


class _Row:
    """The files one row names, each once even if two of its columns name it."""

    def __init__(self, number: int) -> None:
        self._number = number
        self.files: list[RowFile] = []
        self.links: list[RowLink] = []
        self.problems: list[PictureProblem] = []

    def problem(self, column: PictureColumn, name: str, message: str) -> None:
        """Note a name that cannot be used."""
        self.problems.append(
            PictureProblem(
                row=self._number, column=column.title, name=name, message=message
            )
        )

    def add(self, file: TableFile, column: PictureColumn) -> None:
        """Take a file, or give one already taken this column's part as well.

        A picture can be the cover and in a set at once, but in two sets it is two.
        """
        for n, held in enumerate(self.files):
            if held.file == file and (
                held.field_key == column.field_key
                or held.field_key is None
                or column.field_key is None
            ):
                self.files[n] = replace(
                    held,
                    cover=held.cover or column.cover,
                    field_key=held.field_key or column.field_key,
                )
                return
        self.files.append(
            RowFile(
                ref=f"row-{self._number}",
                row=self._number,
                file=file,
                cover=column.cover,
                field_key=column.field_key,
            )
        )

    def link(self, url: str, column: PictureColumn) -> None:
        """Take a web address, merged as `add` merges a file named twice."""
        for n, held in enumerate(self.links):
            if held.url == url and (
                held.field_key == column.field_key
                or held.field_key is None
                or column.field_key is None
            ):
                self.links[n] = replace(
                    held,
                    cover=held.cover or column.cover,
                    field_key=held.field_key or column.field_key,
                )
                return
        self.links.append(
            RowLink(
                ref=f"row-{self._number}",
                row=self._number,
                column=column.title,
                url=url,
                cover=column.cover,
                field_key=column.field_key,
            )
        )


def _named(
    cell: str, index: FileIndex, separator: str
) -> list[tuple[str, TableFile | str]]:
    """Each name in a cell with its file, or why it has none.

    The whole cell is tried first, as a file's own name may hold the separator.
    """
    whole = cell.strip()
    if not whole:
        return []
    match = index.find(whole)
    if not isinstance(match, str):
        return [(whole, match)]
    names = [part.strip() for part in whole.split(separator) if part.strip()]
    found = [(name, index.find(name)) for name in names]
    # A web address may hold the separator: unless every part is a name of its own,
    # the whole cell is the one address.
    if is_web_address(whole) and any(
        isinstance(part, str) and not is_web_address(name) for name, part in found
    ):
        return [(whole, match)]
    return found
