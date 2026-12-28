"""Atomic owner-stamped imports over reflected tables."""

from typing import TYPE_CHECKING

from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError

from app.modules.backup.adapters.persistence.database_restorer import (
    SqlAlchemyDatabaseRestorer,
)
from app.modules.backup.adapters.persistence.row_codec import decode_row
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
    CorruptBackupError,
    ImportCollisionError,
    RestoreTargetNotEmptyError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

    from sqlalchemy import Table
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

    from app.modules.backup.adapters.persistence.database_restorer import RebuildDerived
    from app.modules.backup.ports.archive_member import ArchiveMember
    from app.modules.backup.ports.user_import_validator import UserImportValidator


class SqlAlchemyUserDatabaseRestorer(SqlAlchemyDatabaseRestorer):
    """Import without changing accounts, permissions or existing owners' rows."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        validator: UserImportValidator,
        *,
        rebuild_derived: RebuildDerived,
    ) -> None:
        super().__init__(session_factory, rebuild_derived=rebuild_derived)
        self._validator = validator

    async def has_content(self, owner_id: UUID) -> bool:
        """Return whether any owned table holds a row of the owner's."""
        async with self._session_factory() as session:
            connection = await session.connection()
            tables = {table.name: table for table in await self._tables(connection)}
            return await self._owns_any(connection, tables, owner_id)

    async def import_user(
        self, members: AsyncIterator[ArchiveMember], *, new_owner_id: UUID
    ) -> None:
        """Hold content-table locks through validation, inserts and media writes."""
        try:
            async with self._session_factory() as session, session.begin():
                connection = await session.connection()
                tables = {table.name: table for table in await self._tables(connection)}
                names = ", ".join(
                    connection.dialect.identifier_preparer.format_table(tables[name])
                    for name in USER_TABLES
                )
                await connection.execute(text(f"LOCK TABLE {names} IN EXCLUSIVE MODE"))
                await self._assert_empty(connection, tables, new_owner_id)
                imported: dict[str, set[str]] = {name: set() for name in USER_TABLES}
                seen: set[str] = set()
                skipped: dict[str, set[str]] = {n: set() for n in SOFT_DELETABLE}
                async for member in members:
                    name = import_table_name(member.name, seen)
                    async for raw in read_rows(member.chunks):
                        if skip_row(name, raw, skipped):
                            continue
                        row = prepare_row(name, raw, new_owner_id)
                        await self._validator.validate(name, row)
                        _validate_references(name, row, imported)
                        await self._insert_row(connection, tables[name], row)
                        if "id" in row:
                            imported[name].add(str(row["id"]))
                require_all_tables(seen)
                await self._rebuild_derived(connection, new_owner_id)
        except IntegrityError as exc:
            raise ImportCollisionError(
                "An imported identifier already exists or a reference is invalid."
            ) from exc

    @classmethod
    async def _assert_empty(
        cls, connection: AsyncConnection, tables: dict[str, Table], owner_id: UUID
    ) -> None:
        if await cls._owns_any(connection, tables, owner_id):
            raise RestoreTargetNotEmptyError(
                "Import requires an account without existing content."
            )

    @staticmethod
    async def _owns_any(
        connection: AsyncConnection, tables: dict[str, Table], owner_id: UUID
    ) -> bool:
        for name in OWNED_TABLES:
            query = select(tables[name]).where(tables[name].c.owner_id == owner_id)
            if await connection.scalar(select(query.exists())):
                return True
        return False

    @staticmethod
    async def _insert_row(
        connection: AsyncConnection, table: Table, row: dict[str, object]
    ) -> None:
        await connection.execute(insert(table).values(**decode_row(row, table)))


def _validate_references(
    name: str, row: dict[str, object], imported: dict[str, set[str]]
) -> None:
    """Reject links from the incoming content into another account's data."""
    references = {
        "edges": (("source_id", "nodes"), ("target_id", "nodes")),
        "collection_members": (("collection_id", "collections"), ("item_id", "nodes")),
        "media_attachments": (("asset_id", "media_assets"),),
        "node_favourites": (("node_id", "nodes"),),
        "collection_favourites": (("collection_id", "collections"),),
        "enrichment_links": (("item_id", "nodes"),),
        "enrichment_rejected_matches": (("item_id", "nodes"),),
        "enrichment_type_sources": (("type_id", "node_types"),),
    }
    for key, target in references.get(name, ()):
        if str(row.get(key)) not in imported[target]:
            raise CorruptBackupError(
                "User archive references content outside the import."
            )
    if name == "media_attachments":
        # A file is on an item or a connection, and both come earlier in the archive.
        parent = {"node": "nodes", "edge": "edges"}.get(str(row.get("target_type")))
        if parent is None:
            raise CorruptBackupError(
                "User archive has an unsupported attachment target."
            )
        if str(row.get("target_id")) not in imported[parent]:
            raise CorruptBackupError(
                "User archive references content outside the import."
            )
