"""The pictures and files zipped with a CSV, and finding the ones its cells name."""

import mimetypes
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable

# Mapping targets for a column of file names. `$` cannot be in a field's key, so these
# never clash with a field called `cover` or `files`.
COVER_TARGET: Final = "$cover"
FILES_TARGET: Final = "$files"
# The kind of field that holds a set of pictures and files.
MEDIA_KIND: Final = "media"
# How deep a folder in the zip is looked into for names.
_MAX_DEPTH: Final = 20


@dataclass(frozen=True, slots=True, kw_only=True)
class TableFile:
    """A file in the zip, by its whole name there."""

    name: str
    size: int

    @property
    def filename(self) -> str:
        """Its name without the folders it is in."""
        return self.name.replace("\\", "/").rpartition("/")[2]

    @property
    def content_type(self) -> str:
        """What its name says it is; an upload looks at its bytes as well."""
        guessed, _ = mimetypes.guess_type(self.filename)
        return guessed or "application/octet-stream"


@dataclass(frozen=True, slots=True, kw_only=True)
class RowFile:
    """A file that goes on the item a row becomes."""

    ref: str
    row: int
    file: TableFile
    cover: bool = False
    field_key: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RowLink:
    """A file a cell gives the web address of, fetched for the item a row becomes."""

    ref: str
    row: int
    column: str
    url: str
    cover: bool = False
    field_key: str | None = None


def is_web_address(name: str) -> bool:
    """Whether a cell's name is an http(s) address rather than a file in the zip."""
    text = name.strip()
    return (
        text.casefold().startswith(("http://", "https://"))
        and len(text) > len("https://")
        and not any(char.isspace() for char in text)
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class PictureProblem:
    """A cell that names a file which cannot be used; the row is still imported."""

    row: int
    column: str
    name: str
    message: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PictureReport:
    """What a zip's files come to: used, asked for but not usable, and left over.

    `links` counts the web addresses that will be fetched, whose size is not known
    until then.
    """

    files: int = 0
    files_size: int = 0
    unused: int = 0
    problems: tuple[PictureProblem, ...] = ()
    links: int = 0


def _parts(name: str) -> tuple[str, ...]:
    """A name's folders and file name, compared without case or accent encoding."""
    plain = unicodedata.normalize("NFC", name).casefold().replace("\\", "/")
    parts = (part.strip() for part in plain.split("/"))
    return tuple(part for part in parts if part not in {"", "."})


class FileIndex:
    """Finds a zip's files by name, with as much of the folder as a cell gives.

    `sleeve.jpg` finds `photos/Sleeve.JPG`. When two files share a name the cell needs
    the folder too. Names are only ever looked up here, never used as a path.
    """

    def __init__(self, files: Iterable[TableFile]) -> None:
        self._by_end: dict[tuple[str, ...], list[TableFile]] = {}
        self._whole: dict[tuple[str, ...], list[TableFile]] = {}
        for file in files:
            parts = _parts(file.name)
            self._whole.setdefault(parts, []).append(file)
            for start in range(max(0, len(parts) - _MAX_DEPTH), len(parts)):
                self._by_end.setdefault(parts[start:], []).append(file)

    def find(self, name: str) -> TableFile | str:
        """The file `name` means, or why there is not exactly one."""
        parts = _parts(name)
        whole = self._whole.get(parts)
        found = whole or self._by_end.get(parts, [])
        if len(found) == 1:
            return found[0]
        # Two that differ only by case are told apart by writing the case.
        same = [file for file in found if file.name == name.strip()]
        if same:
            return same[0]
        if whole:
            return f"{len(found)} files differ from this name only by case or accents"
        if found:
            return f"{len(found)} files have this name, so write its folder too"
        if is_web_address(name):
            return "this is a web address; put the picture in the zip"
        return "it is not in the zip"
