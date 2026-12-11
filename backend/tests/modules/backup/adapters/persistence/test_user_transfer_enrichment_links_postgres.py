"""Enrichment links in the reflected personal export and import."""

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


async def test_links_export_for_the_owners_live_items_and_import_to_the_destination(
    snapshot_database: str,
) -> None:
    """Links keep their item ids; another person's, and a deleted item's, stay out."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    owner, other, destination, item, deleted, private = (uuid7() for _ in range(6))
    try:
        async with engine.begin() as connection:
            for identifier, username in (
                (owner, "owner"),
                (other, "other"),
                (destination, "destination"),
            ):
                await connection.execute(
                    text("""INSERT INTO users
                    (id, username, display_name, password_hash, role,
                    password_expired, disabled, created_at, updated_at)
                    VALUES (:id, :name, :name, 'hash', 'member',
                    false, false, now(), now())"""),
                    {"id": identifier, "name": username},
                )
            for node_id, user_id, gone in (
                (item, owner, False),
                (deleted, owner, True),
                (private, other, False),
            ):
                await connection.execute(
                    text("""INSERT INTO nodes
                    (id, owner_id, name, attributes, tags, created_at, updated_at,
                    deleted_at)
                    VALUES (:id, :owner, 'n', '{}', '[]', now(), now(),
                    CASE WHEN :gone THEN now() END)"""),
                    {"id": node_id, "owner": user_id, "gone": gone},
                )
                await connection.execute(
                    text("""INSERT INTO enrichment_links
                    (id, owner_id, item_id, provider, kind, external_id, fields,
                    fetched_at, created_at, updated_at)
                    VALUES (:id, :owner, :item, 'open_library', 'book', :ext,
                    '{"title": "h"}', now(), now(), now())"""),
                    {
                        "id": uuid7(),
                        "owner": user_id,
                        "item": node_id,
                        "ext": f"OL-{node_id}",
                    },
                )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(owner)
            )
        }
        exported = [
            json.loads(line)
            for line in members["data/enrichment_links.ndjson"].splitlines()
        ]
        assert [row["item_id"] for row in exported] == [str(item)]
        async with engine.begin() as connection:
            await connection.execute(
                text("DELETE FROM enrichment_links WHERE owner_id=:o"), {"o": owner}
            )
            await connection.execute(
                text("DELETE FROM nodes WHERE owner_id=:o"), {"o": owner}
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
                    text("SELECT owner_id, item_id, fields FROM enrichment_links")
                )
            ).all()
        assert {(row.owner_id, row.item_id) for row in rows} == {
            (destination, item),
            (other, private),
        }
    finally:
        await engine.dispose()


async def test_a_link_to_an_item_outside_the_archive_is_refused(
    snapshot_database: str,
) -> None:
    """An archive cannot attach a link to another account's item."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    destination, foreign_item = uuid7(), uuid7()
    row = {
        "id": str(uuid7()),
        "owner_id": str(uuid7()),
        "item_id": str(foreign_item),
        "provider": "open_library",
        "kind": "book",
        "external_id": "OL1M",
        "fields": {},
        "fetched_at": "2026-01-01T00:00:00+00:00",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("""INSERT INTO users
                (id, username, display_name, password_hash, role,
                password_expired, disabled, created_at, updated_at)
                VALUES (:id, 'dest', 'dest', 'hash', 'member',
                false, false, now(), now())"""),
                {"id": destination},
            )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(destination)
            )
        }
        members["data/enrichment_links.ndjson"] = json.dumps(row).encode() + b"\n"
        restorer = SqlAlchemyUserDatabaseRestorer(
            factory, BackupUserImportValidator(), rebuild_derived=rebuild_points
        )

        with pytest.raises(CorruptBackupError):
            await restorer.import_user(
                InMemoryBackupReader(members).members(), new_owner_id=destination
            )
    finally:
        await engine.dispose()
