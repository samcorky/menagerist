"""Enrichment links travel with a personal export and import."""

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

TABLE = "data/enrichment_links.ndjson"
LATER_TABLES = {
    "data/enrichment_rejected_matches.ndjson",
    "data/enrichment_type_sources.ndjson",
    "data/areas.ndjson",
    "data/saved_views.ndjson",
    "data/saved_mappings.ndjson",
}


class _SnapshotWithoutEnrichmentLinks(InMemoryUserDatabaseSnapshot):
    """A snapshot as written before enrichment links existed."""

    def export(self, *, scope: ContentFilter) -> AsyncGenerator[ArchiveMember]:
        inner = super().export(scope=scope)

        async def members() -> AsyncGenerator[ArchiveMember]:
            async for member in inner:
                # An archive from before enrichment links also predates type sources.
                if member.name not in {TABLE, *LATER_TABLES}:
                    yield member

        return members()


def _tables(
    mine: Actor, other: Actor, item_id: UUID, other_item: UUID
) -> dict[str, list[dict[str, object]]]:
    return {
        "nodes": [
            {"id": item_id, "owner_id": mine.id, "name": "Dune", "type": None},
            {"id": other_item, "owner_id": other.id, "name": "Secret", "type": None},
        ],
        "enrichment_links": [
            {
                "id": uuid7(),
                "owner_id": mine.id,
                "item_id": item_id,
                "provider": "open_library",
                "kind": "book",
                "external_id": "OL1M",
                "fields": {"title": "h1"},
            },
            {
                "id": uuid7(),
                "owner_id": other.id,
                "item_id": other_item,
                "provider": "open_library",
                "kind": "book",
                "external_id": "OL-private",
                "fields": {"title": "h2"},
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


async def test_links_round_trip_to_the_importer_keeping_item_ids() -> None:
    """Links come back owned by the importer, pointing at the same items."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    item_id = uuid7()
    tables = _tables(mine, other, item_id, uuid7())
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)
    importer = Actor(id=uuid7())

    restorer = await _import(store, backup_id, importer)

    [link] = restorer.tables["enrichment_links"]
    assert str(link["owner_id"]) == str(importer.id)
    assert str(link["item_id"]) == str(item_id)
    assert (link["provider"], link["external_id"]) == ("open_library", "OL1M")


async def test_another_persons_links_are_not_exported() -> None:
    """The archive holds only the exporter's own links."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    tables = _tables(mine, other, uuid7(), uuid7())
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)

    payload = b"".join(store.members[backup_id].values())

    assert b"OL-private" not in payload


async def test_an_archive_from_before_enrichment_links_still_imports() -> None:
    """An export made before the table existed has no such member, and imports."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    tables = _tables(mine, other, uuid7(), uuid7())
    store, backup_id = await _export(
        _SnapshotWithoutEnrichmentLinks("rev", tables), mine
    )

    restorer = await _import(store, backup_id, Actor(id=uuid7()))

    assert restorer.tables["nodes"][0]["name"] == "Dune"
    assert restorer.tables.get("enrichment_links", []) == []


async def test_a_link_to_an_item_that_was_not_imported_is_dropped() -> None:
    """A soft-deleted item is left out, so its link does not dangle."""
    mine, other = Actor(id=uuid7()), Actor(id=uuid7())
    item_id = uuid7()
    tables = _tables(mine, other, item_id, uuid7())
    tables["nodes"][0]["deleted_at"] = "2026-01-01T00:00:00+00:00"
    store, backup_id = await _export(InMemoryUserDatabaseSnapshot("rev", tables), mine)

    restorer = await _import(store, backup_id, Actor(id=uuid7()))

    assert restorer.tables.get("enrichment_links", []) == []
