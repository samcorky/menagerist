"""Enrichment type sources travel with a personal export and import."""

from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from app.modules.backup.adapters.media.in_memory_media_files import InMemoryMediaFiles
from app.modules.backup.adapters.persistence.in_memory_user_database_restorer import (
    InMemoryUserDatabaseRestorer,
)
from app.modules.backup.adapters.persistence.in_memory_user_database_snapshot import (
    InMemoryUserDatabaseSnapshot,
)
from app.modules.backup.adapters.storage.in_memory_backup_store import (
    InMemoryBackupStore,
)
from app.modules.backup.adapters.storage.in_memory_backup_workspace import (
    InMemoryBackupWorkspace,
)
from app.modules.backup.application.export_user_data import (
    ExportUserData,
    ExportUserDataCommand,
)
from app.modules.backup.application.import_user_data import (
    ImportUserData,
    ImportUserDataCommand,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from app.modules.backup.ports.archive_member import ArchiveMember
    from app.shared_kernel.content_filter import ContentFilter

TABLE = "data/enrichment_type_sources.ndjson"


class _SnapshotWithoutTypeSources(InMemoryUserDatabaseSnapshot):
    """A snapshot as written before type sources existed."""

    def export(self, *, scope: ContentFilter) -> AsyncGenerator[ArchiveMember]:
        inner = super().export(scope=scope)

        async def members() -> AsyncGenerator[ArchiveMember]:
            async for member in inner:
                if member.name not in (
                    TABLE,
                    "data/areas.ndjson",
                    "data/saved_views.ndjson",
                    "data/saved_mappings.ndjson",
                ):
                    yield member

        return members()


def _tables(
    mine: Actor, other: Actor, type_id: UUID, other_type: UUID
) -> dict[str, list[dict[str, object]]]:
    return {
        "node_types": [
            {"id": type_id, "owner_id": mine.id, "slug": "film", "label": "Film"},
            {"id": other_type, "owner_id": other.id, "slug": "x", "label": "Secret"},
        ],
        "enrichment_type_sources": [
            {
                "id": uuid7(),
                "owner_id": mine.id,
                "type_id": type_id,
                "provider": "tmdb",
                "kind": "movie",
                "mapping": {"title": "name"},
            },
            {
                "id": uuid7(),
                "owner_id": other.id,
                "type_id": other_type,
                "provider": "private-source",
                "kind": "movie",
                "mapping": {},
            },
        ],
    }


async def _export(
    snapshot: InMemoryUserDatabaseSnapshot, actor: Actor
) -> tuple[InMemoryBackupStore, UUID]:
    store = InMemoryBackupStore()
    summary = await ExportUserData(
        store,
        snapshot,
        InMemoryMediaFiles(),
        InMemoryAccessGuard(),
        app_version="test",
    ).handle(ExportUserDataCommand(), actor)
    return store, summary.id


async def _import(
    store: InMemoryBackupStore, backup_id: UUID, actor: Actor
) -> InMemoryUserDatabaseRestorer:
    restorer = InMemoryUserDatabaseRestorer("rev")
    await ImportUserData(
        store,
        restorer,
        InMemoryMediaFiles(),
        InMemoryBackupWorkspace(),
        InMemoryAccessGuard(),
    ).handle(ImportUserDataCommand(backup_id=backup_id), actor)
    return restorer


async def test_sources_round_trip_to_the_importer_keeping_type_ids() -> None:
    """Sources come back owned by the importer, on the same types."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    type_id = uuid7()
    tables = _tables(mine, other, type_id, uuid7())
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)
    importer = Actor(id=uuid7())

    restorer = await _import(store, backup_id, importer)

    [source] = restorer.tables["enrichment_type_sources"]
    assert str(source["owner_id"]) == str(importer.id)
    assert str(source["type_id"]) == str(type_id)
    assert (source["provider"], source["kind"]) == ("tmdb", "movie")


async def test_another_persons_sources_are_not_exported() -> None:
    """The archive holds only the exporter's own sources."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    tables = _tables(mine, other, uuid7(), uuid7())
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)

    payload = b"".join(store.members[backup_id].values())

    assert b"private-source" not in payload


async def test_an_archive_from_before_type_sources_still_imports() -> None:
    """An export made before the table existed has no such member, and imports."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    tables = _tables(mine, other, uuid7(), uuid7())
    store, backup_id = await _export(_SnapshotWithoutTypeSources("rev", tables), mine)

    restorer = await _import(store, backup_id, Actor(id=uuid7()))

    assert restorer.tables["node_types"][0]["label"] == "Film"
    assert restorer.tables.get("enrichment_type_sources", []) == []


async def test_a_source_of_a_type_that_was_not_imported_is_dropped() -> None:
    """A soft-deleted type is left out, so its sources do not dangle."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    tables = _tables(mine, other, uuid7(), uuid7())
    tables["node_types"][0]["deleted_at"] = "2026-01-01T00:00:00+00:00"
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)

    restorer = await _import(store, backup_id, Actor(id=uuid7()))

    assert restorer.tables.get("enrichment_type_sources", []) == []
