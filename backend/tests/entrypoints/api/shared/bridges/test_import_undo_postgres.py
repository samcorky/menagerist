"""Undoing an import over the real modules and database (#237)."""

import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared import import_jobs
from app.entrypoints.api.shared.bridges.collection_history import (
    build_collection_history,
)
from app.entrypoints.api.shared.bridges.example_targets import build_cover_stores
from app.entrypoints.api.shared.bridges.import_undo import (
    CollectionCreationUndo,
    FreshChoiceLists,
    open_undo_import,
)
from app.entrypoints.api.shared.bridges.media_history import build_item_history
from app.entrypoints.api.shared.bridges.transfer_media import MediaPackTarget
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    build_collection_stores,
    build_graph_stores,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    build_collections_repos,
)
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.application.undo_import import UndoImportCommand
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.import_undo import KeptReason
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.transfer.adapters.persistence.unit_of_work import create_transfer_uow
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.table_archives import InMemoryTableArchives
from app.modules.transfer.application.stored_imports import (
    QueueImportUndo,
    QueueImportUndoCommand,
    QueueItemImport,
    QueueItemImportCommand,
    RunQueuedImportsCommand,
    UploadItemImport,
    UploadItemImportCommand,
)
from app.modules.transfer.domain.bundle import (
    BundleCollection,
    BundleConnection,
    BundleItem,
    BundleItemType,
)
from app.modules.transfer.domain.bundle_archive import ArchivedAttachment
from app.modules.transfer.domain.item_import import (
    ImportOptions,
    ImportStatus,
    ItemImport,
    UndoOutcome,
)
from app.modules.transfer.domain.tabular import ColumnMapping
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.job_queue import InMemoryJobQueue

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

ME = Actor(id=uuid.UUID(int=0xA7), roles=frozenset({"admin"}))
MINE = ContentFilter.of(ME.id)


_TABLES = (
    "collection_members",
    "collections",
    "media_attachments",
    "media_assets",
    "edges",
    "nodes",
    "node_types",
    "edge_types",
    "history_entries",
    "source_links",
    "item_imports",
)


@pytest.fixture
async def session_factory(
    postgres_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Real sessions, as the modules read in one while they write in another."""
    engine = create_async_engine(postgres_url)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        async with engine.begin() as connection:
            for table in _TABLES:
                await connection.execute(text(f"DELETE FROM {table}"))
        await engine.dispose()


async def _png() -> AsyncGenerator[bytes]:
    out = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(out, "PNG")
    yield out.getvalue()


@pytest.mark.integration
async def test_an_import_is_undone_across_the_modules(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """What the person left alone goes; what they put to use stays as it was given."""
    run = uuid.uuid7()
    storage = InMemoryMediaStorage()
    graph = GraphPackTarget(build_graph_stores(session_factory), ME, run_id=run)
    collections = CollectionPackTarget(
        build_collection_stores(session_factory, build_collection_history),
        ME,
        run_id=run,
    )
    own = CollectionPackTarget(build_collection_stores(session_factory), ME)

    async def keeps_location() -> bool:
        return False

    media = MediaPackTarget(
        build_cover_stores(session_factory, build_item_history),
        ME,
        storage=storage,
        max_size=1_000_000,
        removes_location=keeps_location,
        run_id=run,
    )
    await graph.create_item_type(BundleItemType(ref="t", slug="film", label="Film"), {})
    going, filed, edited = [
        (
            await graph.create_item(
                BundleItem(ref=name, type_ref="t", name=name), type_slug="film"
            )
        ).entity_id
        for name in ("Going", "Filed", "Edited")
    ]
    edge = await graph.create_connection(
        BundleConnection(source_ref="a", target_ref="b", type_ref="by"),
        source_id=going,
        target_id=filed,
        type_slug="by",
    )
    shelf = await collections.create_collection(
        BundleCollection(ref="c", name="Shelf"), item_ids=[going, filed]
    )
    for item in (going, edited):
        refused = await media.attach(
            ArchivedAttachment(
                sha256="0" * 64, filename="a.png", item_ref="a", cover=True
            ),
            content_type="image/png",
            entity_id=item,
            chunks=_png(),
        )
        assert refused is None
    await own.create_collection(
        BundleCollection(ref="d", name="Mine"), item_ids=[filed]
    )
    await GraphPackTarget(build_graph_stores(session_factory), ME).update_item(
        edited, {"description": "Signed"}
    )

    async with open_undo_import(session_factory, ME, storage) as undo:
        done = await undo.handle(UndoImportCommand(run_id=run), ME)

    assert {k.label: k.reason for k in done.kept} == {
        "Filed": KeptReason.IN_USE,
        "Edited": KeptReason.EDITED,
        "Film": KeptReason.IN_USE,
        "By": KeptReason.NEEDED,
    }
    assert done.gone == {going, edge.entity_id}
    assert (done.collections_removed, done.files_removed, done.types_removed) == (
        1,
        1,
        0,
    )
    async with session_factory() as session:
        repos = build_graph_repos(session)
        assert await repos.nodes.get(going, scope=MINE) is None
        assert await repos.nodes.get_deleted(going, scope=MINE) is not None
        assert await repos.nodes.get(edited, scope=MINE) is not None
        shelves = build_collections_repos(session).collections
        assert await shelves.get(shelf.entity_id, scope=MINE) is None


async def test_a_refused_collection_is_kept() -> None:
    """The refusal is reported, not raised, so the rest is still undone."""

    class Refusing:
        async def handle(self, *_: object) -> None:
            raise ForbiddenError("no")

    entry = HistoryEntry.for_subject(
        SubjectKind.COLLECTION,
        uuid.uuid7(),
        ME.id,
        HistoryKind.COLLECTION_CREATED,
        ME,
        {},
        datetime.now(UTC),
        cause=ChangeCause.IMPORT,
        run_id=uuid.uuid7(),
    )
    undo = CollectionCreationUndo(Refusing())  # type: ignore[arg-type]
    assert await undo.undo_creation(entry, ME, uuid.uuid7()) is KeptReason.NOT_ALLOWED


@pytest.mark.integration
async def test_a_list_is_read_in_a_session_of_its_own(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """One that is not there is unknown."""
    lists = FreshChoiceLists(session_factory, MINE)
    assert await lists.options(str(uuid.uuid7())) is None


class _Accounts:
    """Runs every import as the same person."""

    async def actor_for(
        self, owner_id: uuid.UUID, grants: frozenset[str] | None
    ) -> Actor:
        """The person."""
        return ME


@pytest.mark.integration
async def test_a_corrected_file_can_be_imported_after_an_undo(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole way through the worker: import, change, undo, and import again."""
    monkeypatch.setattr(import_jobs, "build_import_actors", lambda _: _Accounts())
    store = InMemoryImportFileStore()
    drain = import_jobs.build_run_queued_imports(session_factory, store)
    guard, now = InMemoryAccessGuard(), datetime.now(UTC)
    graph = GraphPackTarget(build_graph_stores(session_factory), ME)
    await graph.create_item_type(BundleItemType(ref="t", slug="film", label="Film"), {})
    options = ImportOptions(
        item_type="film",
        mapping=(ColumnMapping(column="title", target="name"),),
        key_field="name",
    )

    async def run(names: str) -> uuid.UUID:
        async def chunks() -> AsyncGenerator[bytes]:
            yield f"title\n{names}\n".encode()

        item = await UploadItemImport(
            create_transfer_uow(session_factory),
            guard,
            store,
            InMemoryTableArchives(store),
            timedelta(hours=1),
        ).handle(
            UploadItemImportCommand(filename="f.csv", chunks=chunks(), now=now), ME
        )
        await QueueItemImport(
            create_transfer_uow(session_factory), guard, InMemoryJobQueue()
        ).handle(
            QueueItemImportCommand(import_id=item.id, options=options, now=now), ME
        )
        await drain.handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
        return item.id

    async def read(import_id: uuid.UUID) -> ItemImport:
        async with create_transfer_uow(session_factory) as repos:
            found = await repos.imports.get(import_id, scope=MINE)
        assert found is not None
        return found

    first = await run("Alien\nDune")
    assert (await read(first)).can_undo
    await QueueImportUndo(
        create_transfer_uow(session_factory), guard, InMemoryJobQueue()
    ).handle(QueueImportUndoCommand(import_id=first, now=now), ME)
    await drain.handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    undone = await read(first)
    assert undone.status is ImportStatus.UNDONE, undone.undo_failure
    assert undone.undo == UndoOutcome(items_removed=2)

    again = await read(await run("Alien\nDune"))
    assert again.outcome is not None
    assert again.outcome.items_added == 2
    nothing = await read(await run("Alien\nDune"))
    assert not nothing.can_undo
