"""Read a CSV file into headers and rows, and suggest where its columns go."""

import codecs
import csv
import io
import unicodedata
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, NamedTuple

from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.tabular import (
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    ColumnMapping,
    CsvEncoding,
    FieldSpec,
)
from app.shared_kernel.field_names import name_index, plain

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

_DELIMITERS = (",", ";", "\t")
_ALIASES = {
    "name": frozenset({"name", "title"}),
    "description": frozenset({"description", "notes", "note"}),
    "tags": frozenset({"tags", "tag"}),
}


@dataclass(frozen=True, kw_only=True, eq=False)
class CsvTable:
    """A file's headers and, under them, one tuple of cell text per row."""

    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    # The spreadsheet row of each of `rows`; the header is row 1, blank lines count.
    numbers: tuple[int, ...] = ()
    # The encoding the bytes were read as, named as people know it.
    encoding: CsvEncoding = CsvEncoding.UTF_8


def normalise_text(text: str) -> str:
    """Return `text` composed (NFC), trimmed, with each run of spaces as one space.

    Keys and names are compared in this form, so a stray space or a differently
    encoded accent in a cell does not make a second key or a second item.
    """
    return " ".join(unicodedata.normalize("NFC", text).split())


def read_csv(data: bytes) -> CsvTable:
    """Read `data` as CSV in UTF-8, UTF-16 or Windows-1252.

    Row numbers in messages follow a spreadsheet: the header is row 1.

    Raises:
        InvalidImportFileError: the file is too big, empty, in no encoding read
            here, or its headers or rows are not usable.
    """
    if len(data) > MAX_IMPORT_BYTES:
        raise InvalidImportFileError(
            f"The file is over the {MAX_IMPORT_BYTES // (1024 * 1024)} MB limit."
        )
    text, encoding = _decode(data)
    if not text.strip():
        raise InvalidImportFileError("The file is empty.")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    try:
        return replace(_table(reader), encoding=encoding)
    except csv.Error as error:
        raise InvalidImportFileError(f"The file is not valid CSV: {error}") from None


class _Decoded(NamedTuple):
    text: str
    encoding: CsvEncoding


_UTF16_MARKS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)


def _decode(data: bytes) -> _Decoded:
    """Return the text of `data` and the encoding it was read as.

    A byte-order mark names the encoding. Without one, text that is valid UTF-8 is
    UTF-8 (text in a legacy encoding almost never is), and anything else is read as
    Windows-1252, which is what Excel's plain "CSV" writes on Western Windows.
    """
    candidates: Sequence[CsvEncoding]
    if data.startswith(_UTF16_MARKS):
        candidates = (CsvEncoding.UTF_16,)
    elif b"\0" in data:
        # Text in UTF-8 or Windows-1252 has no NUL; binary files nearly always do.
        candidates = ()
    else:
        candidates = (CsvEncoding.UTF_8, CsvEncoding.WINDOWS_1252)
    for encoding in candidates:
        try:
            return _Decoded(data.decode(encoding.codec), encoding)
        except UnicodeDecodeError:
            continue
    raise InvalidImportFileError(
        "The file is not text in UTF-8, UTF-16 or Windows-1252."
    )


def _delimiter(text: str) -> str:
    header = text.splitlines()[0]
    return max(_DELIMITERS, key=header.count)


def _table(reader: Iterator[list[str]]) -> CsvTable:
    headers = tuple(cell.strip() for cell in next(reader))
    if not all(headers) or len(set(headers)) != len(headers):
        raise InvalidImportFileError(
            "Every column needs its own name in the header row."
        )
    rows: list[tuple[str, ...]] = []
    numbers: list[int] = []
    for number, cells in enumerate(reader, start=2):
        if not cells:
            continue
        if len(cells) != len(headers):
            raise InvalidImportFileError(
                f"Row {number} has {len(cells)} cells but the header has "
                + f"{len(headers)}."
            )
        rows.append(tuple(cells))
        numbers.append(number)
        if len(rows) > MAX_IMPORT_ROWS:
            raise InvalidImportFileError(
                f"The file has more than the {MAX_IMPORT_ROWS:,} rows allowed."
            )
    return CsvTable(headers=headers, rows=tuple(rows), numbers=tuple(numbers))


def suggest_mapping(
    headers: Sequence[str], fields: Sequence[FieldSpec]
) -> list[ColumnMapping]:
    """Suggest a target for each header: a field by key or title, else a built-in.

    A target is suggested for one column only; the first match wins.
    """
    by_name = name_index([(field.key, field.title) for field in fields], _ALIASES)
    halves = _place_halves(headers, fields)
    used: set[str] = set()
    suggested: list[ColumnMapping] = []
    for header in headers:
        found = halves.get(header) or by_name.get(plain(header))
        if found is not None and found not in used:
            used.add(found)
            suggested.append(ColumnMapping(column=header, target=found))
        else:
            suggested.append(ColumnMapping(column=header, target=None))
    return suggested


_LATITUDE = frozenset({"latitude", "lat"})
_LONGITUDE = frozenset({"longitude", "lon", "lng", "long"})


def _place_halves(
    headers: Sequence[str], fields: Sequence[FieldSpec]
) -> dict[str, str]:
    """Targets for a latitude and a longitude column, when both are there.

    They go to the type's first location field, so a file with a pair needs no mapping.
    """
    place = next((f for f in fields if f.kind == "location" and f.importable), None)
    lat = next((h for h in headers if plain(h) in _LATITUDE), None)
    lon = next((h for h in headers if plain(h) in _LONGITUDE), None)
    if place is None or lat is None or lon is None:
        return {}
    return {lat: f"{place.key}.lat", lon: f"{place.key}.lon"}
