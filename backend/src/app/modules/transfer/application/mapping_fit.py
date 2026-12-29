"""How well each saved mapping fits an uploaded CSV, and what it lacks.

A mapping fits fully when the file has every column it names, the item type still
has every field it fills, its connection types are still there and its key column
can still be read. It fits partly when the file has some of its columns, and not
at all when it has none, so it is not offered.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.transfer.application.csv_rows import read_csv
from app.modules.transfer.application.item_import import (
    BUILT_IN_TARGETS,
    ZippedFiles,
    check_target,
)
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.application.row_pictures import with_picture_fields
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.saved_mapping import SavedMapping
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from app.modules.transfer.domain.tabular import ConnectionColumn, FieldSpec
    from app.modules.transfer.ports.targets import GraphTarget
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

# What a row's key cannot be read from, as the import has it.
_NOT_KEYS = frozenset({"description", "tags"})


class Fit(StrEnum):
    """How much of a saved mapping a file can use."""

    FULL = "full"
    PARTIAL = "partial"


@dataclass(frozen=True, kw_only=True)
class MappingFit:
    """A saved mapping the file can use, and what of it cannot be used.

    What the item type or the person no longer has is named by kind, as a field key, a
    kept detail and a connection type can share a name: `gone_fields` are the keys
    of fields it fills, `gone_details` the titles of kept details that are now
    fields of the type, and `gone_connections` the connection types it uses.
    `key_missing` says its key column cannot be
    read, so the key has to be chosen again rather than the file imported without.
    """

    mapping: SavedMapping
    fit: Fit
    missing_columns: tuple[str, ...]
    gone_fields: tuple[str, ...]
    gone_details: tuple[str, ...]
    gone_connections: tuple[str, ...]
    key_missing: bool


def judge(
    mapping: SavedMapping,
    headers: Collection[str],
    fields: Sequence[FieldSpec],
    gone_connections: Collection[str] = (),
) -> MappingFit | None:
    """How well `mapping` fits a file with `headers`, or `None` if not at all.

    `gone_connections` are the columns of its connections whose connection type or
    item type is gone.
    """
    settings = mapping.settings
    by_key = {field.key: field for field in fields}
    named = [e for e in settings.mapping if e.target is not None or e.extra]
    columns = [e.column for e in named] + [c.column for c in settings.connections]
    if not any(column in headers for column in columns):
        return None
    usable: set[str] = set()
    gone_fields: list[str] = []
    gone_details: list[str] = []
    for entry in named:
        if entry.extra is not None:
            clash = entry.extra.key in by_key or entry.extra.key in BUILT_IN_TARGETS
            if clash:
                gone_details.append(entry.extra.title)
            elif entry.column in headers:
                usable.add(entry.extra.key)
            continue
        target = str(entry.target)
        try:
            check_target(target, by_key)
        except InvalidImportFileError:
            gone_fields.append(target)
            continue
        if entry.column in headers:
            usable.add(target)
    connections = tuple(
        c.relationship_type
        for c in settings.connections
        if c.column in gone_connections
    )
    missing = tuple(dict.fromkeys(c for c in columns if c not in headers))
    key = settings.key_field
    key_missing = key is not None and (key not in usable or key in _NOT_KEYS)
    gone = gone_fields or gone_details or connections
    whole = not missing and not gone and not key_missing
    return MappingFit(
        mapping=mapping,
        fit=Fit.FULL if whole else Fit.PARTIAL,
        missing_columns=missing,
        gone_fields=tuple(gone_fields),
        gone_details=tuple(gone_details),
        gone_connections=connections,
        key_missing=key_missing,
    )


@dataclass(frozen=True, kw_only=True, eq=False)
class FitMappingsRequest:
    """A CSV, possibly zipped with its pictures, and the mappings to try on it."""

    data: bytes
    mappings: tuple[SavedMapping, ...]
    zipped: ZippedFiles | None = None
    # Whether a cell's web address is a file to fetch, as the instance allows.
    fetch_links: bool = False


class FitMappings(UseCase[FitMappingsRequest, tuple[MappingFit, ...]]):
    """Say which saved mappings fit a CSV, full fits first, then by name.

    A mapping for an item type the person no longer has is left out.

    Raises:
        ValidationError: the file is not a usable CSV.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    def __init__(self, guard: AccessGuard, graph: GraphTarget) -> None:
        """Initialise with the access guard and the graph target."""
        self._guard = guard
        self._graph = graph

    async def _handle(
        self, request: FitMappingsRequest, actor: Actor
    ) -> tuple[MappingFit, ...]:
        """Read the file's headers, then judge each mapping against its type."""
        headers = frozenset(read_csv(request.data).headers)
        has_files = request.zipped is not None or request.fetch_links
        fields: dict[str, list[FieldSpec] | None] = {}
        fits: list[MappingFit] = []
        for mapping in request.mappings:
            slug = mapping.item_type
            if slug not in fields:
                fields[slug] = await self._graph.item_type_fields(slug)
            found = fields[slug]
            if found is None:
                continue
            gone = [
                c.column
                for c in mapping.settings.connections
                if not await self._connects(c)
            ]
            fit = judge(
                mapping, headers, with_picture_fields(found, has_files=has_files), gone
            )
            if fit is not None:
                fits.append(fit)
        return tuple(
            sorted(fits, key=lambda f: (f.fit is not Fit.FULL, f.mapping.name.lower()))
        )

    async def _connects(self, column: ConnectionColumn) -> bool:
        """Whether the person still has the column's connection type and item type."""
        slug = column.relationship_type
        return (
            await self._graph.slug_taken(EntityKind.RELATIONSHIP_TYPE, slug)
            and await self._graph.item_type_fields(column.item_type) is not None
        )
