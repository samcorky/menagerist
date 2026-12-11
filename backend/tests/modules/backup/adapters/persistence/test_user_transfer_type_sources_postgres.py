"""Enrichment type sources in the reflected personal export and import."""

import json
from uuid import uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.backup_user_validator import (
    BackupUserImportValidator,
)
from app.modules.backup.adapters.persistence.user_database_restorer import (
    SqlAlchemyUserDatabaseRestorer,
)
from app.modules.backup.adapters.persistence.user_database_snapshot import (
    SqlAlchemyUserDatabaseSnapshot,
)
from app.modules.backup.adapters.storage.in_memory_backup_reader import (
    InMemoryBackupReader,
)
from app.modules.backup.domain.errors import CorruptBackupError
from app.modules.graph.adapters.persistence.node_points import rebuild_points
from app.shared_kernel.content_filter import ContentFilter

pytestmark = pytest.mark.integration

_USER = """INSERT INTO users
    (id, username, display_name, password_hash, role,
    password_expired, disabled, created_at, updated_at)
    VALUES (:id, :name, :name, 'hash', 'member', false, false, now(), now())"""
_TYPE = """INSERT INTO node_types
    (id, owner_id, slug, label, created_at, updated_at, deleted_at)
    VALUES (:id, :owner, :slug, 'T', now(), now(),
    CASE WHEN :gone THEN now() END)"""
_SOURCE = """INSERT INTO enrichment_type_sources
    (id, owner_id, type_id, provider, kind, mapping, created_at, updated_at)
    VALUES (:id, :owner, :type, 'tmdb', 'movie', '{"title": "name"}',
    now(), now())"""


async def test_sources_export_for_the_owners_live_types_and_import_to_the_destination(
    snapshot_database: str,
) -> None:
    """Sources keep their type ids; another person's, and a deleted type's, stay out."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    owner, other, destination, film, deleted, private = (uuid7() for _ in range(6))
    try:
        async with engine.begin() as connection:
            for identifier, username in (
                (owner, "owner"),
                (other, "other"),
                (destination, "destination"),
            ):
                await connection.execute(
                    text(_USER), {"id": identifier, "name": username}
                )
            for type_id, user_id, gone in (
                (film, owner, False),
                (deleted, owner, True),
                (private, other, False),
            ):
                await connection.execute(
                    text(_TYPE),
                    {
                        "id": type_id,
                        "owner": user_id,
                        "slug": f"t-{type_id}",
                        "gone": gone,
                    },
                )
                await connection.execute(
                    text(_SOURCE), {"id": uuid7(), "owner": user_id, "type": type_id}
                )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(owner)
            )
        }
        exported = [
            json.loads(line)
            for line in members["data/enrichment_type_sources.ndjson"].splitlines()
        ]
        assert [row["type_id"] for row in exported] == [str(film)]
        async with engine.begin() as connection:
            for table in ("enrichment_type_sources", "node_types"):
                await connection.execute(
                    text(f"DELETE FROM {table} WHERE owner_id=:o"), {"o": owner}
                )

        restorer = SqlAlchemyUserDatabaseRestorer(
            factory, BackupUserImportValidator(), rebuild_derived=rebuild_points
        )
        await restorer.import_user(
            InMemoryBackupReader(members).members(), new_owner_id=destination
        )

        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text("SELECT owner_id, type_id FROM enrichment_type_sources")
                )
            ).all()
        assert {(row.owner_id, row.type_id) for row in rows} == {
            (destination, film),
            (other, private),
        }
    finally:
        await engine.dispose()


async def test_a_source_for_a_type_outside_the_archive_is_refused(
    snapshot_database: str,
) -> None:
    """An archive cannot attach a source to another account's type."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    destination = uuid7()
    row = {
        "id": str(uuid7()),
        "owner_id": str(uuid7()),
        "type_id": str(uuid7()),
        "provider": "tmdb",
        "kind": "movie",
        "mapping": {},
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    try:
        async with engine.begin() as connection:
            await connection.execute(text(_USER), {"id": destination, "name": "dest"})
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(destination)
            )
        }
        line = json.dumps(row).encode() + b"\n"
        members["data/enrichment_type_sources.ndjson"] = line
        restorer = SqlAlchemyUserDatabaseRestorer(
            factory, BackupUserImportValidator(), rebuild_derived=rebuild_points
        )

        with pytest.raises(CorruptBackupError):
            await restorer.import_user(
                InMemoryBackupReader(members).members(), new_owner_id=destination
            )
    finally:
        await engine.dispose()
