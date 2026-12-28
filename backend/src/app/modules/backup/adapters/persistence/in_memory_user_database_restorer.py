from copy import deepcopy
from typing import TYPE_CHECKING

from app.modules.backup.adapters.persistence.in_memory_user_import_validator import (
    InMemoryUserImportValidator,
)
from app.modules.backup.adapters.persistence.user_database_restorer import (
    _validate_references,
)
from app.modules.backup.adapters.persistence.user_transfer_rows import (
    OWNED_TABLES,
    SOFT_DELETABLE,
    USER_TABLES,
    import_table_name,
    prepare_row,
    read_rows,
    require_all_tables,
    skip_row,
)
from app.modules.backup.domain.errors import (
    ImportCollisionError,
    RestoreTargetNotEmptyError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

    from app.modules.backup.ports.archive_member import ArchiveMember
    from app.modules.backup.ports.user_import_validator import UserImportValidator


def _owns_any(tables: dict[str, list[dict[str, object]]], owner_id: UUID) -> bool:
    return any(
        str(row.get("owner_id")) == str(owner_id)
        for name in OWNED_TABLES
        for row in tables.get(name, [])
    )


class InMemoryUserDatabaseRestorer:
    """First-class transactional user import."""

    def __init__(
        self,
        revision: str,
        tables: dict[str, list[dict[str, object]]] | None = None,
        *,
        validator: UserImportValidator | None = None,
    ) -> None:
        self.revision = revision
        self.tables = tables if tables is not None else {}
        self._validator = validator or InMemoryUserImportValidator()

    async def has_content(self, owner_id: UUID) -> bool:
        """Return whether any owned table holds a row of the owner's."""
        return _owns_any(self.tables, owner_id)

    async def schema_revision(self) -> str:
        """Return the configured destination revision."""
        return self.revision

    async def import_user(
        self, members: AsyncIterator[ArchiveMember], *, new_owner_id: UUID
    ) -> None:
        """Publish staged rows only after the entire member stream succeeds."""
        target = deepcopy(self.tables)
        if _owns_any(target, new_owner_id):
            raise RestoreTargetNotEmptyError(
                "Import requires an account without existing content."
            )
        imported: dict[str, set[str]] = {name: set() for name in USER_TABLES}
        seen: set[str] = set()
        skipped: dict[str, set[str]] = {n: set() for n in SOFT_DELETABLE}
        async for member in members:
            name = import_table_name(member.name, seen)
            rows = target.setdefault(name, [])
            async for raw in read_rows(member.chunks):
                if skip_row(name, raw, skipped):
                    continue
                row = prepare_row(name, raw, new_owner_id)
                await self._validator.validate(name, row)
                _validate_references(name, row, imported)
                existing = (
                    next(
                        (
                            item
                            for item in rows
                            if str(item.get("id")) == str(row.get("id"))
                        ),
                        None,
                    )
                    if "id" in row
                    else None
                )
                if existing is not None:
                    raise ImportCollisionError("Imported identifier already exists.")
                rows.append(row)
                _record_identifier(name, row, imported)
        require_all_tables(seen)
        self.tables.clear()
        self.tables.update(target)


def _record_identifier(
    name: str, row: dict[str, object], imported: dict[str, set[str]]
) -> None:
    if "id" in row:
        imported[name].add(str(row["id"]))
