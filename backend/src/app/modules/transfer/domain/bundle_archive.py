"""A bundle with its pictures and files beside it: what the archive's manifest says.

The archive is a zip of three things: `bundle.json`, the plain bundle file, which still
imports on its own; `manifest.json`, which lists every file and what it is attached to;
and the originals, each stored once as `media/<sha256>`. Thumbnails are not in it, as
an import makes its own.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from app.modules.transfer.domain.errors import InvalidBundleError

ARCHIVE_FORMAT: Final = "menagerist-bundle-files"
ARCHIVE_VERSION: Final = 1
MANIFEST_MEMBER: Final = "manifest.json"
BUNDLE_MEMBER: Final = "bundle.json"
MEDIA_PREFIX: Final = "media/"
# What one archive may list, so reading it is bounded whatever it claims.
MAX_ARCHIVE_FILES: Final = 50_000
MAX_ATTACHMENTS: Final = 100_000
MAX_MANIFEST_BYTES: Final = 64 * 1024 * 1024
MAX_BUNDLE_BYTES: Final = 128 * 1024 * 1024
MAX_FILE_NAME: Final = 255
_MAX_TEXT: Final = 2000
_MAX_ENDING: Final = 20

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchivedFile:
    """One original in the archive, named by its checksum."""

    sha256: str
    size: int
    content_type: str

    @property
    def member(self) -> str:
        """Its name inside the archive."""
        return f"{MEDIA_PREFIX}{self.sha256}"


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchivedAttachment:
    """A file on an item, by the item's ref, or on a connection, by its place.

    `source_provider` and `source_ref` credit a picture kept from a source.
    """

    sha256: str
    filename: str
    item_ref: str | None = None
    connection: int | None = None
    cover: bool = False
    field_key: str | None = None
    source_provider: str | None = None
    source_ref: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchiveManifest:
    """Every file in the archive, and what each is attached to, in order."""

    files: tuple[ArchivedFile, ...] = ()
    attachments: tuple[ArchivedAttachment, ...] = ()

    @property
    def total_size(self) -> int:
        """The size of all the files together, each counted once."""
        return sum(file.size for file in self.files)

    @property
    def attached_size(self) -> int:
        """What attaching everything stores: each attachment has a copy of its own."""
        sizes = {file.sha256: file.size for file in self.files}
        return sum(sizes[a.sha256] for a in self.attachments)

    def by_sha256(self) -> dict[str, ArchivedFile]:
        """The files by their checksum."""
        return {file.sha256: file for file in self.files}


def short_name(filename: str) -> str:
    """The name, cut to what a manifest takes without losing its ending."""
    if len(filename) <= MAX_FILE_NAME:
        return filename
    stem, dot, ending = filename.rpartition(".")
    if not dot or len(ending) > _MAX_ENDING:
        return filename[:MAX_FILE_NAME]
    return f"{stem[: MAX_FILE_NAME - len(ending) - 1]}.{ending}"


def manifest_to_data(manifest: ArchiveManifest) -> dict[str, Any]:
    """The manifest as `manifest_from_data` reads it, leaving out what is not set."""
    attachments = []
    for a in manifest.attachments:
        entry: dict[str, Any] = {"sha256": a.sha256, "filename": a.filename}
        optional = {
            "item": a.item_ref,
            "connection": a.connection,
            "cover": a.cover or None,
            "set": a.field_key,
            "source_provider": a.source_provider,
            "source_ref": a.source_ref,
        }
        entry.update({k: v for k, v in optional.items() if v is not None})
        attachments.append(entry)
    return {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "files": [
            {"sha256": f.sha256, "size": f.size, "content_type": f.content_type}
            for f in manifest.files
        ],
        "attachments": attachments,
    }


def is_media_member(name: str) -> bool:
    """Whether `name` is one a file in an archive may have."""
    return (
        name.startswith(MEDIA_PREFIX)
        and _SHA256.fullmatch(name.removeprefix(MEDIA_PREFIX)) is not None
    )


def _entry(value: object, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise InvalidBundleError(f"{where} must be an object")
    return value


def _entries(data: Mapping[str, Any], key: str, limit: int) -> list[Mapping[str, Any]]:
    value = data.get(key)
    if not isinstance(value, list):
        raise InvalidBundleError(f"The file list needs {key}")
    if len(value) > limit:
        raise InvalidBundleError(f"The file lists more than {limit:,} {key}")
    return [_entry(item, f"{key}[{n}]") for n, item in enumerate(value)]


def _text(entry: Mapping[str, Any], key: str, where: str, limit: int) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise InvalidBundleError(f"{where} needs a {key} of up to {limit} characters")
    if "\x00" in value:
        raise InvalidBundleError(f"{where} has a {key} the database cannot keep")
    return value


def _optional(entry: Mapping[str, Any], key: str, where: str) -> str | None:
    return None if entry.get(key) is None else _text(entry, key, where, _MAX_TEXT)


def _count(entry: Mapping[str, Any], key: str, where: str) -> int:
    value = entry.get(key)
    if type(value) is not int or value < 0:
        raise InvalidBundleError(f"{where} needs a {key} that is a whole number")
    return value


def _file(entry: Mapping[str, Any], where: str) -> ArchivedFile:
    sha256 = _text(entry, "sha256", where, 64)
    if _SHA256.fullmatch(sha256) is None:
        raise InvalidBundleError(f"{where} has a checksum that is not SHA-256")
    return ArchivedFile(
        sha256=sha256,
        size=_count(entry, "size", where),
        content_type=_text(entry, "content_type", where, MAX_FILE_NAME),
    )


def _attachment(entry: Mapping[str, Any], where: str) -> ArchivedAttachment:
    item_ref = _optional(entry, "item", where)
    connection = (
        None if entry.get("connection") is None else _count(entry, "connection", where)
    )
    if (item_ref is None) == (connection is None):
        raise InvalidBundleError(f"{where} must name an item or a connection, not both")
    return ArchivedAttachment(
        sha256=_text(entry, "sha256", where, 64),
        filename=_text(entry, "filename", where, MAX_FILE_NAME),
        item_ref=item_ref,
        connection=connection,
        cover=entry.get("cover") is True,
        field_key=_optional(entry, "set", where),
        source_provider=_optional(entry, "source_provider", where),
        source_ref=_optional(entry, "source_ref", where),
    )


def manifest_from_data(data: object) -> ArchiveManifest:
    """Read a manifest, refusing one that is malformed or contradicts itself.

    Raises:
        InvalidBundleError: something in it is missing, wrong or repeated.
    """
    root = _entry(data, MANIFEST_MEMBER)
    if root.get("format") != ARCHIVE_FORMAT:
        raise InvalidBundleError("This zip is not one Menagerist exported.")
    if root.get("version") != ARCHIVE_VERSION:
        raise InvalidBundleError(
            "This zip was made by a version of Menagerist this one cannot read."
        )
    manifest = ArchiveManifest(
        files=tuple(
            _file(entry, f"files[{n}]")
            for n, entry in enumerate(_entries(root, "files", MAX_ARCHIVE_FILES))
        ),
        attachments=tuple(
            _attachment(entry, f"attachments[{n}]")
            for n, entry in enumerate(_entries(root, "attachments", MAX_ATTACHMENTS))
        ),
    )
    known = manifest.by_sha256()
    if len(known) != len(manifest.files):
        raise InvalidBundleError("The zip lists the same file twice.")
    covers: set[str | int | None] = set()
    for attachment in manifest.attachments:
        if attachment.sha256 not in known:
            raise InvalidBundleError(
                f"The zip attaches '{attachment.filename}' but does not list it."
            )
        if attachment.cover:
            owner = attachment.item_ref or attachment.connection
            if owner in covers:
                raise InvalidBundleError("The zip gives one item two covers.")
            covers.add(owner)
    return manifest


def check_attachments(manifest: ArchiveManifest, bundle: Mapping[str, Any]) -> None:
    """Refuse a manifest that attaches files to what the bundle does not hold.

    Raises:
        InvalidBundleError: an item or a connection it names is not in the bundle.
    """
    items = bundle.get("items")
    refs = {
        item.get("ref")
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, Mapping)
    }
    connections = bundle.get("connections")
    count = len(connections) if isinstance(connections, list) else 0
    for attachment in manifest.attachments:
        found = (
            attachment.item_ref in refs
            if attachment.connection is None
            else attachment.connection < count
        )
        if not found:
            raise InvalidBundleError(
                f"The zip attaches '{attachment.filename}' to something it does not "
                + "hold."
            )
