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
from app.modules.backup.domain.errors import ImportCollisionError
from app.modules.graph.adapters.persistence.node_points import rebuild_points
from app.shared_kernel.content_filter import ContentFilter

pytestmark = pytest.mark.integration


async def test_reflected_user_transfer_keeps_other_accounts(
    snapshot_database: str,
) -> None:
    """SQL exports isolate owners and import preserves ids with a new owner."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    owner, other, destination, item, private, type_id = (uuid7() for _ in range(6))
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
                    VALUES (:id, :name, :name, 'secret-hash', 'member',
                    false, false, now(), now())"""),
                    {"id": identifier, "name": username},
                )
            await connection.execute(
                text("""INSERT INTO node_types
                (id, slug, label, attributes_schema, created_at, updated_at)
                VALUES (:id,'book','Book',NULL,now(),now())"""),
                {"id": type_id},
            )
            await connection.execute(
                text("""INSERT INTO node_types
                (id, owner_id, slug, label, attributes_schema, parent,
                created_at, updated_at)
                VALUES (:id,:owner,'novel','Novel',NULL,'book',now(),now())"""),
                {"id": uuid7(), "owner": owner},
            )
            for identifier, user_id, name in (
                (item, owner, "Mine"),
                (private, other, "Private"),
            ):
                await connection.execute(
                    text("""INSERT INTO nodes
                    (id, owner_id, name, type, attributes, tags,
                    created_at, updated_at)
                    VALUES (:id,:owner,:name,'book','{}','[]',now(),now())"""),
                    {"id": identifier, "owner": user_id, "name": name},
                )
            for user_id, node_id in ((owner, item), (other, item), (other, private)):
                await connection.execute(
                    text("""INSERT INTO node_favourites (user_id, node_id, created_at)
                    VALUES (:user, :node, now())"""),
                    {"user": user_id, "node": node_id},
                )
        snapshot = SqlAlchemyUserDatabaseSnapshot(factory)
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in snapshot.export(scope=ContentFilter.of(owner))
        }
        assert b"secret-hash" not in b"".join(members.values())
        assert b"Private" not in b"".join(members.values())
        assert "data/users.ndjson" not in members
        assert json.loads(members["data/nodes.ndjson"])["id"] == str(item)
        # A subtype's parent travels with its row.
        types = [
            json.loads(line) for line in members["data/node_types.ndjson"].splitlines()
        ]
        assert {row["slug"]: row["parent"] for row in types} == {"novel": "book"}
        starred = [
            json.loads(line)
            for line in members["data/node_favourites.ndjson"].splitlines()
        ]
        assert [(row["user_id"], row["node_id"]) for row in starred] == [
            (str(owner), str(item))
        ]
        restorer = SqlAlchemyUserDatabaseRestorer(
            factory, BackupUserImportValidator(), rebuild_derived=rebuild_points
        )
        assert await restorer.has_content(owner) is True
        assert await restorer.has_content(destination) is False
        with pytest.raises(ImportCollisionError):
            await restorer.import_user(
                InMemoryBackupReader(members).members(), new_owner_id=destination
            )
        async with engine.begin() as connection:
            await connection.execute(
                text("DELETE FROM nodes WHERE id=:id"), {"id": item}
            )
            await connection.execute(text("DELETE FROM node_types WHERE slug='novel'"))
        await restorer.import_user(
            InMemoryBackupReader(members).members(), new_owner_id=destination
        )
        async with engine.connect() as connection:
            assert (
                await connection.scalar(
                    text("SELECT owner_id FROM nodes WHERE id=:id"), {"id": item}
                )
                == destination
            )
            assert (
                await connection.scalar(
                    text("SELECT owner_id FROM nodes WHERE id=:id"), {"id": private}
                )
                == other
            )
            restored = (
                await connection.execute(
                    text("SELECT owner_id, parent FROM node_types WHERE slug='novel'")
                )
            ).one()
            assert (restored.owner_id, restored.parent) == (destination, "book")
            favourites = (
                await connection.execute(
                    text("SELECT user_id, node_id FROM node_favourites")
                )
            ).all()
            # The import gives the item's star to the importing account; the other
            # person's stars on their own item are untouched.
            assert {(row.user_id, row.node_id) for row in favourites} == {
                (destination, item),
                (other, private),
            }
            assert await connection.scalar(text("SELECT count(*) FROM users")) == 3
    finally:
        await engine.dispose()


async def test_collection_favourites_travel_only_for_the_exporting_person(
    snapshot_database: str,
) -> None:
    """Another person's star on a collection stays behind; the import re-owns mine."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    owner, other, destination, mine, theirs = (uuid7() for _ in range(5))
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
            for identifier, user_id, name in (
                (mine, owner, "Mine"),
                (theirs, other, "Theirs"),
            ):
                await connection.execute(
                    text("""INSERT INTO collections
                    (id, owner_id, name, slug, kind, visibility, created_at, updated_at)
                    VALUES (:id,:owner,:name,:name,'manual','private',now(),now())"""),
                    {"id": identifier, "owner": user_id, "name": name},
                )
            for user_id, collection_id in (
                (owner, mine),
                (other, mine),
                (other, theirs),
            ):
                await connection.execute(
                    text("""INSERT INTO collection_favourites
                    (user_id, collection_id, created_at)
                    VALUES (:user, :collection, now())"""),
                    {"user": user_id, "collection": collection_id},
                )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(owner)
            )
        }
        starred = [
            json.loads(line)
            for line in members["data/collection_favourites.ndjson"].splitlines()
        ]
        assert [(r["user_id"], r["collection_id"]) for r in starred] == [
            (str(owner), str(mine))
        ]
        async with engine.begin() as connection:
            await connection.execute(
                text("DELETE FROM collections WHERE id=:id"), {"id": mine}
            )
        await SqlAlchemyUserDatabaseRestorer(
            factory, BackupUserImportValidator(), rebuild_derived=rebuild_points
        ).import_user(InMemoryBackupReader(members).members(), new_owner_id=destination)
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text("SELECT user_id, collection_id FROM collection_favourites")
                )
            ).all()
        assert {(row.user_id, row.collection_id) for row in rows} == {
            (destination, mine),
            (other, theirs),
        }
    finally:
        await engine.dispose()


async def test_presets_export_whole_and_import_without_reusing_donor_rows(
    snapshot_database: str,
) -> None:
    """All of a person's live presets travel; the importer's copies are its own."""
    engine = create_async_engine(snapshot_database)
    factory = async_sessionmaker(engine)
    owner, other, destination = uuid7(), uuid7(), uuid7()
    used, unused, deleted, theirs = (uuid7() for _ in range(4))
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
            for identifier, user_id, label, gone in (
                (used, owner, "Used", False),
                (unused, owner, "Unused", False),
                (deleted, owner, "Deleted", True),
                (theirs, other, "Theirs", False),
            ):
                await connection.execute(
                    text("""INSERT INTO presets
                    (id, owner_id, kind, label, definition, version,
                    created_at, updated_at, deleted_at)
                    VALUES (:id, :owner, 'choice_list', :label,
                    '{"options": ["a"]}', 1, now(), now(),
                    CASE WHEN :gone THEN now() END)"""),
                    {"id": identifier, "owner": user_id, "label": label, "gone": gone},
                )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(factory).export(
                scope=ContentFilter.of(owner)
            )
        }
        exported = {
            json.loads(line)["id"]
            for line in members["data/presets.ndjson"].splitlines()
        }
        assert exported == {str(used), str(unused)}
        async with engine.begin() as connection:
            await connection.execute(
                text("DELETE FROM presets WHERE id IN (:a, :b)"),
                {"a": used, "b": unused},
            )
            await connection.execute(
                text("""INSERT INTO presets
                (id, owner_id, kind, label, definition, version,
                created_at, updated_at)
                VALUES (:id, :owner, 'choice_list', 'Used',
                '{"options": ["a"]}', 1, now(), now())"""),
                {"id": uuid7(), "owner": other},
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
                    text("SELECT id, owner_id, label FROM presets ORDER BY label")
                )
            ).all()
        assert {(row.id, row.owner_id) for row in rows} >= {
            (used, destination),
            (unused, destination),
        }
        # The other person's identical "Used" list was not linked to.
        assert sum(row.label == "Used" for row in rows) == 2
    finally:
        await engine.dispose()


async def test_files_on_a_connection_are_exported_with_it(
    snapshot_database: str,
) -> None:
    """A person's own live connection brings its files; another's does not."""
    engine = create_async_engine(snapshot_database)
    owner, other, a, b, theirs = (uuid7() for _ in range(5))
    mine, foreign, asset, foreign_asset = (uuid7() for _ in range(4))
    try:
        async with engine.begin() as connection:
            for identifier, username in ((owner, "owner"), (other, "other")):
                await connection.execute(
                    text("""INSERT INTO users
                    (id, username, display_name, password_hash, role,
                    password_expired, disabled, created_at, updated_at)
                    VALUES (:id, :name, :name, 'secret-hash', 'member',
                    false, false, now(), now())"""),
                    {"id": identifier, "name": username},
                )
            for identifier, user_id in ((a, owner), (b, owner), (theirs, other)):
                await connection.execute(
                    text("""INSERT INTO nodes
                    (id, owner_id, name, type, attributes, tags,
                    created_at, updated_at)
                    VALUES (:id,:owner,'Item',NULL,'{}','[]',now(),now())"""),
                    {"id": identifier, "owner": user_id},
                )
            for identifier, user_id, source, target in (
                (mine, owner, a, b),
                (foreign, other, theirs, theirs),
            ):
                await connection.execute(
                    text("""INSERT INTO edges
                    (id, owner_id, source_id, target_id, type, attributes,
                    created_at, updated_at)
                    VALUES (:id,:owner,:source,:target,'knows','{}',now(),now())"""),
                    {
                        "id": identifier,
                        "owner": user_id,
                        "source": source,
                        "target": target,
                    },
                )
            for identifier, user_id, target in (
                (asset, owner, mine),
                (foreign_asset, other, foreign),
            ):
                await connection.execute(
                    text("""INSERT INTO media_assets
                    (id, owner_id, filename, content_type, size, sha256, status,
                    has_thumbnail, created_at, updated_at)
                    VALUES (:id,:owner,'r.jpg','image/jpeg',4,'x','attached',
                    false,now(),now())"""),
                    {"id": identifier, "owner": user_id},
                )
                await connection.execute(
                    text("""INSERT INTO media_attachments
                    (id, asset_id, target_type, target_id, created_at, updated_at)
                    VALUES (:id,:asset,'edge',:target,now(),now())"""),
                    {"id": uuid7(), "asset": identifier, "target": target},
                )
        members = {
            member.name: b"".join([chunk async for chunk in member.chunks])
            async for member in SqlAlchemyUserDatabaseSnapshot(
                async_sessionmaker(engine)
            ).export(scope=ContentFilter.of(owner))
        }
        [row] = [
            json.loads(line)
            for line in members["data/media_attachments.ndjson"].splitlines()
        ]
        assert (row["target_type"], row["target_id"]) == ("edge", str(mine))
    finally:
        await engine.dispose()
