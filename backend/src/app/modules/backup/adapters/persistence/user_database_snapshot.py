"""Owner-filtered reflected database snapshots."""

from typing import TYPE_CHECKING

from sqlalchemy import JSON, MetaData, and_, false, or_, select

from app.modules.backup.adapters.persistence.database_snapshot import (
    SqlAlchemyDatabaseSnapshot,
)
from app.modules.backup.adapters.persistence.user_transfer_rows import USER_TABLES
from app.modules.backup.domain.errors import CorruptBackupError
from app.modules.backup.ports.archive_member import ArchiveMember

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator
    from uuid import UUID

    from sqlalchemy import Table
    from sqlalchemy.ext.asyncio import AsyncConnection
    from sqlalchemy.sql.elements import ColumnElement

    from app.shared_kernel.content_filter import ContentFilter


class SqlAlchemyUserDatabaseSnapshot(SqlAlchemyDatabaseSnapshot):
    """Stream one person's content without any account or authentication rows."""

    async def export(self, *, scope: ContentFilter) -> AsyncGenerator[ArchiveMember]:  # type: ignore[override]
        """Take a repeatable snapshot of one person's content."""
        if scope.user_id is None:
            raise CorruptBackupError("User export requires one owner.")
        async with self._session_factory() as session:
            connection = await session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            metadata = MetaData()
            await connection.run_sync(metadata.reflect)
            tables = metadata.tables
            predicates = self._predicates(tables, scope.user_id)
            for name in USER_TABLES:
                yield ArchiveMember(
                    name=f"data/{name}.ndjson",
                    chunks=self._filtered_rows(
                        connection, tables[name], predicates[name]
                    ),
                )

    @staticmethod
    def _predicates(
        tables: dict[str, Table], owner_id: UUID
    ) -> dict[str, ColumnElement[bool]]:
        predicates: dict[str, ColumnElement[bool]] = {
            name: false() for name in USER_TABLES
        }
        for name in (
            "presets",
            "node_types",
            "edge_types",
            "nodes",
            "edges",
            "collections",
            "media_assets",
            "example_installations",
            "source_links",
            "enrichment_links",
            "enrichment_rejected_matches",
            "enrichment_type_sources",
            "areas",
            "saved_views",
            "saved_mappings",
        ):
            predicates[name] = tables[name].c.owner_id == owner_id
        # Soft-deleted content is left out.
        for name in (
            "presets",
            "node_types",
            "edge_types",
            "nodes",
            "edges",
            "collections",
            "saved_views",
        ):
            predicates[name] = and_(
                predicates[name], tables[name].c.deleted_at.is_(None)
            )
        nodes = select(tables["nodes"].c.id).where(predicates["nodes"])
        predicates["edges"] = and_(
            predicates["edges"],
            tables["edges"].c.source_id.in_(nodes),
            tables["edges"].c.target_id.in_(nodes),
        )
        predicates["collection_members"] = and_(
            tables["collection_members"].c.collection_id.in_(
                select(tables["collections"].c.id).where(predicates["collections"])
            ),
            tables["collection_members"].c.item_id.in_(nodes),
        )
        predicates["media_attachments"] = and_(
            tables["media_attachments"].c.asset_id.in_(
                select(tables["media_assets"].c.id).where(predicates["media_assets"])
            ),
            or_(
                and_(
                    tables["media_attachments"].c.target_type == "node",
                    tables["media_attachments"].c.target_id.in_(nodes),
                ),
                and_(
                    tables["media_attachments"].c.target_type == "edge",
                    tables["media_attachments"].c.target_id.in_(
                        select(tables["edges"].c.id).where(predicates["edges"])
                    ),
                ),
            ),
        )
        # A link to an item the export leaves out (soft-deleted) would dangle.
        predicates["enrichment_links"] = and_(
            predicates["enrichment_links"],
            tables["enrichment_links"].c.item_id.in_(nodes),
        )
        predicates["enrichment_rejected_matches"] = and_(
            predicates["enrichment_rejected_matches"],
            tables["enrichment_rejected_matches"].c.item_id.in_(nodes),
        )
        # A source of a type the export leaves out (soft-deleted) would dangle.
        predicates["enrichment_type_sources"] = and_(
            predicates["enrichment_type_sources"],
            tables["enrichment_type_sources"].c.type_id.in_(
                select(tables["node_types"].c.id).where(predicates["node_types"])
            ),
        )
        # Only the exporting person's own favourites; other people's stay with them.
        predicates["node_favourites"] = and_(
            tables["node_favourites"].c.user_id == owner_id,
            tables["node_favourites"].c.node_id.in_(nodes),
        )
        predicates["collection_favourites"] = and_(
            tables["collection_favourites"].c.user_id == owner_id,
            tables["collection_favourites"].c.collection_id.in_(
                select(tables["collections"].c.id).where(predicates["collections"])
            ),
        )
        return predicates

    @staticmethod
    async def _filtered_rows(
        connection: AsyncConnection, table: Table, predicate: ColumnElement[bool]
    ) -> AsyncIterator[bytes]:
        from app.modules.backup.adapters.persistence.row_codec import encode_row

        json_columns = [column for column in table.c if isinstance(column.type, JSON)]
        query = select(
            table,
            *(
                column.is_(None).label(f"$null_{column.name}")
                for column in json_columns
            ),
        ).where(predicate)
        async with connection.stream(query.execution_options(yield_per=1000)) as result:
            async for row in result.mappings():
                values = {column.name: row[column.name] for column in table.c}
                json_nulls = [
                    column.name
                    for column in json_columns
                    if values[column.name] is None and not row[f"$null_{column.name}"]
                ]
                if json_nulls:
                    values["$json_nulls"] = json_nulls
                yield encode_row(values)
