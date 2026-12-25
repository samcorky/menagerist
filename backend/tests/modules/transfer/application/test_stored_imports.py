"""CSV files uploaded once, imported by id on the worker, in turns."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import Mock

import pytest

from app.modules.transfer.adapters.persistence.in_memory_import_undoer import (
    InMemoryImportUndoer,
)
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.table_archives import InMemoryTableArchives
from app.modules.transfer.application.item_import import (
    IMPORT_PHASES,
    ImportItems,
    InspectItemImport,
    PlanItemImport,
)
from app.modules.transfer.application.stored_imports import (
    ITEM_IMPORTS_JOB,
    DeleteItemImport,
    GetItemImport,
    InspectStoredImportQuery,
    InspectStoredItemImport,
    ItemImportQuery,
    ItemImportSort,
    ItemImportView,
    ListItemImports,
    ListItemImportsQuery,
    PlanStoredItemImport,
    PruneItemImports,
    PruneItemImportsCommand,
    QueueImportUndo,
    QueueImportUndoCommand,
    QueueItemImport,
    QueueItemImportCommand,
    RecordItemImportProgress,
    RecordItemImportProgressCommand,
    RunQueuedImports,
    RunQueuedImportsCommand,
    StoredImportCommand,
    TableUploads,
    UploadItemImport,
    UploadItemImportCommand,
)
from app.modules.transfer.application.undo_item_import import UndoItemImport
from app.modules.transfer.domain.bundle import BundleItemType
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import (
    ImportFileTooLargeError,
    ImportNotFoundError,
    InvalidImportStateError,
)
from app.modules.transfer.domain.item_import import (
    ImportKind,
    ImportOptions,
    ImportStatus,
    ItemImport,
    UndoOutcome,
)
from app.modules.transfer.domain.source_link import SourceLink
from app.modules.transfer.domain.tabular import ColumnMapping
from app.modules.transfer.ports.import_undoer import TakenBack
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.job_queue import InMemoryJobQueue
from app.shared_kernel.paging import SortOrder
from app.shared_kernel.progress import ProgressSnapshot, RecordingProgress

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
        InMemoryItemImportRepository,
    )
    from app.modules.transfer.ports.unit_of_work import TransferUnitOfWork
    from app.shared_kernel.progress import ProgressReporter
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
NOW = datetime(2026, 11, 24, 12, tzinfo=UTC)
KEEP = timedelta(hours=24)
RESULTS_KEPT = timedelta(days=30)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {
            "type": "string",
            "title": "Code",
            "maxLength": 3,
            "x-menagerist": {"kind": "text"},
        }
    },
}
CSV = b"title,code\nAlien #1,A1\nAlien #2,A2\n"
OPTIONS = ImportOptions(
    item_type="signature",
    mapping=(
        ColumnMapping(column="title", target="name"),
        ColumnMapping(column="code", target="code"),
    ),
)
SNAPSHOT = ProgressSnapshot(phases=(), message=None, percent=50, outcome="running")


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    for start in range(0, len(data), 7):
        yield data[start : start + 7]


class World:
    """One instance's imports, files and worker queue, shared by everyone."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.repos = shared.transfer_repos
        self.store = InMemoryImportFileStore()
        self.archives = InMemoryTableArchives(self.store)
        self.uploads = TableUploads(self.store, self.archives, 1_000_000)
        self.jobs = InMemoryJobQueue()
        self.guard = InMemoryAccessGuard()
        # Accounts the worker can still run imports for.
        self.accounts = {ALICE.id: ALICE, BOB.id: BOB}
        self.undoer = InMemoryImportUndoer()
        self.reporters: dict[uuid.UUID, RecordingProgress] = {}

    def uow(self) -> TransferUnitOfWork:
        """A unit of work over the shared repositories."""
        return create_in_memory_transfer_uow(self.repos)

    async def give_type(self, actor: Actor) -> None:
        """Give `actor` the item type the files import into."""
        await self.shared.targets(actor).graph.create_item_type(
            BundleItemType(
                ref="signature",
                slug="signature",
                label="Signature",
                attributes_schema=SCHEMA,
            ),
            {},
        )

    async def upload(self, actor: Actor, data: bytes = CSV) -> ItemImport:
        """Upload `data` as `actor`."""
        return await UploadItemImport(
            self.uow(), self.guard, self.store, self.archives, KEEP
        ).handle(
            UploadItemImportCommand(
                filename="signed.csv", chunks=_chunks(data), now=NOW
            ),
            actor,
        )

    async def queue(
        self, actor: Actor, item: ItemImport, options: ImportOptions = OPTIONS
    ) -> ItemImportView:
        """Queue `item` as `actor`."""
        return await QueueItemImport(self.uow(), self.guard, self.jobs).handle(
            QueueItemImportCommand(import_id=item.id, options=options, now=NOW),
            actor,
        )

    async def actor_for(
        self, owner_id: uuid.UUID, grants: frozenset[str] | None
    ) -> Actor | None:
        """The account as it is now, as `ImportActors` answers."""
        found = self.accounts.get(owner_id)
        return None if found is None else Actor(id=found.id, roles=found.roles)

    def drain(self) -> RunQueuedImports:
        """The worker's drain over this world."""

        def importer(
            actor: Actor, progress: ProgressReporter, run_id: uuid.UUID
        ) -> ImportItems:
            targets = self.shared.targets(actor)
            return ImportItems(
                self.uow(), self.guard, targets.presets, targets.graph, progress
            )

        def reporter(import_id: uuid.UUID) -> RecordingProgress:
            return self.reporters.setdefault(import_id, RecordingProgress())

        return RunQueuedImports(
            self.uow,
            self.guard,
            self.store,
            self.uploads,
            self,
            importer,
            # A bundle's own import is tested in `test_stored_bundles.py`.
            lambda _actor, _progress, _run_id: Mock(),
            lambda actor, progress: UndoItemImport(
                self.uow(), self.guard, self.undoer, progress
            ),
            self.undoer,
            reporter,
            RESULTS_KEPT,
        )

    async def get(self, actor: Actor, item: ItemImport) -> ItemImportView:
        """Read `item` as `actor`."""
        return await GetItemImport(self.repos, self.guard).handle(
            ItemImportQuery(import_id=item.id), actor
        )

    def row(self, item: ItemImport) -> ItemImport:
        """The stored import, as the repository holds it."""
        imports = cast("InMemoryItemImportRepository", self.repos.imports)
        return imports.imports[item.id]


@pytest.fixture
def world(shared: Shared) -> World:
    """A fresh world over the shared repositories."""
    return World(shared)


async def test_an_upload_is_stored_privately_with_its_size(world: World) -> None:
    """The bytes go to the owner's store and the record keeps the size."""
    item = await world.upload(ALICE)
    assert item.size == len(CSV)
    assert item.status is ImportStatus.UPLOADED
    assert item.expires_at == NOW + KEEP
    assert world.store.files[ALICE.id, item.id] == CSV
    assert world.row(item) is item


async def test_an_upload_over_the_limit_keeps_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The size is checked while the file streams in."""
    from app.modules.transfer.application import stored_imports

    monkeypatch.setattr(stored_imports, "MAX_IMPORT_BYTES", 10)
    with pytest.raises(ImportFileTooLargeError, match="MB limit"):
        await world.upload(ALICE)
    assert not world.store.files
    assert not world.repos.imports.imports  # type: ignore[attr-defined]


async def test_a_failed_record_removes_the_stored_file(world: World) -> None:
    """A file with no record would never be cleaned up."""

    class Broken:
        async def __aenter__(self) -> None:
            raise RuntimeError("database down")

        async def __aexit__(self, *_: object) -> None:
            return None

    upload = UploadItemImport(Broken(), world.guard, world.store, world.archives, KEEP)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError):
        await upload.handle(
            UploadItemImportCommand(filename="a.csv", chunks=_chunks(CSV), now=NOW),
            ALICE,
        )
    assert not world.store.files


async def test_a_file_is_inspected_and_previewed_by_id(
    world: World, shared: Shared
) -> None:
    """The stored bytes go through the same inspection and preview as an upload."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE)
    targets = shared.targets(ALICE)
    inspection = await InspectStoredItemImport(
        world.repos,
        world.guard,
        world.uploads,
        InspectItemImport(world.guard, targets.presets, targets.graph),
    ).handle(InspectStoredImportQuery(import_id=item.id, item_type="signature"), ALICE)
    assert inspection.headers == ("title", "code")
    assert inspection.row_count == 2
    plan = await PlanStoredItemImport(
        world.repos,
        world.guard,
        world.uploads,
        PlanItemImport(world.repos, world.guard, targets.presets, targets.graph),
    ).handle(StoredImportCommand(import_id=item.id, options=OPTIONS), ALICE)
    assert plan.ready
    assert len(plan.entities) == 2


async def test_someone_else_s_file_is_not_found(world: World, shared: Shared) -> None:
    """Even its id tells another person nothing."""
    item = await world.upload(ALICE)
    with pytest.raises(ImportNotFoundError):
        await world.get(BOB, item)
    targets = shared.targets(BOB)
    with pytest.raises(ImportNotFoundError):
        await InspectStoredItemImport(
            world.repos,
            world.guard,
            world.uploads,
            InspectItemImport(world.guard, targets.presets, targets.graph),
        ).handle(
            InspectStoredImportQuery(import_id=item.id, item_type="signature"), BOB
        )


async def test_a_finished_file_cannot_be_previewed(
    world: World, shared: Shared
) -> None:
    """Its bytes were removed when its import ended."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    targets = shared.targets(ALICE)
    with pytest.raises(InvalidImportStateError, match="no longer stored"):
        await PlanStoredItemImport(
            world.repos,
            world.guard,
            world.uploads,
            PlanItemImport(world.repos, world.guard, targets.presets, targets.graph),
        ).handle(StoredImportCommand(import_id=item.id, options=OPTIONS), ALICE)


async def test_queueing_asks_the_worker_and_says_who_is_ahead(world: World) -> None:
    """The first in line has nothing ahead; the job is asked for each time."""
    first = await world.upload(ALICE)
    second = await world.upload(ALICE)
    one = await world.queue(ALICE, first)
    two = await world.queue(ALICE, second)
    assert (one.ahead, two.ahead) == (0, 1)
    assert world.row(first).options == OPTIONS
    assert world.jobs.requests == [
        (ITEM_IMPORTS_JOB, ALICE.id),
        (ITEM_IMPORTS_JOB, ALICE.id),
    ]


async def test_queueing_keeps_the_token_ceiling(world: World) -> None:
    """The worker runs the import with no more than the token allowed."""
    item = await world.upload(ALICE)
    token = Actor(id=ALICE.id, roles=ALICE.roles, grants=frozenset({"a", "b"}))
    await world.queue(token, item)
    assert world.row(item).grants == frozenset({"a", "b"})


async def test_a_file_is_queued_once(world: World) -> None:
    """Importing it twice would add its rows twice."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    with pytest.raises(InvalidImportStateError):
        await world.queue(ALICE, item)
    assert len(world.jobs.requests) == 1


async def test_the_list_is_the_person_s_own_newest_first(world: World) -> None:
    """Waiting files say how many run before them; the rest say nothing."""
    older = await world.upload(ALICE)
    newer = await world.upload(ALICE)
    await world.upload(BOB)
    await world.queue(ALICE, newer)
    views = await ListItemImports(world.repos, world.guard).handle(
        ListItemImportsQuery(), ALICE
    )
    assert [(v.item.id, v.ahead) for v in views.items] == [
        (newer.id, 0),
        (older.id, None),
    ]


async def test_a_list_with_nothing_waiting_skips_the_queue(world: World) -> None:
    """No place in line is worked out when no file waits."""
    item = await world.upload(ALICE)
    views = await ListItemImports(world.repos, world.guard).handle(
        ListItemImportsQuery(), ALICE
    )
    assert [(v.item.id, v.ahead) for v in views.items] == [(item.id, None)]


async def test_an_uploaded_file_shows_no_place(world: World) -> None:
    """Only a queued file waits."""
    item = await world.upload(ALICE)
    assert (await world.get(ALICE, item)).ahead is None


async def test_deleting_removes_the_record_and_the_file(world: World) -> None:
    """A queued file leaves the queue too."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    await DeleteItemImport(world.uow(), world.guard, world.store).handle(
        ItemImportQuery(import_id=item.id), ALICE
    )
    assert not world.store.files
    with pytest.raises(ImportNotFoundError):
        await world.get(ALICE, item)


async def test_a_running_import_cannot_be_deleted(world: World) -> None:
    """Its rows are being added now."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    world.row(item).start(NOW)
    with pytest.raises(InvalidImportStateError, match="being imported"):
        await DeleteItemImport(world.uow(), world.guard, world.store).handle(
            ItemImportQuery(import_id=item.id), ALICE
        )
    assert world.store.files


async def test_the_worker_imports_as_the_owner_and_keeps_the_result(
    world: World, shared: Shared
) -> None:
    """The items are the owner's; the file goes once the import ends."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    ran = await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert ran == 1
    done = world.row(item)
    assert done.status is ImportStatus.SUCCEEDED
    assert done.outcome is not None
    assert done.outcome.items_added == 2
    assert not world.store.files
    reporter = world.reporters[item.id]
    assert reporter.calls[0] == ("begin", IMPORT_PHASES)
    assert ("start", "check", 2) in reporter.calls
    assert ("start", "add", 2) in reporter.calls
    assert reporter.calls.count(("advance", 1)) == 4
    assert reporter.calls[-1] == ("done",)
    nodes = shared.graph_repos.nodes._nodes.values()  # type: ignore[attr-defined]
    assert {(n.name, n.owner_id) for n in nodes} == {
        ("Alien #1", ALICE.id),
        ("Alien #2", ALICE.id),
    }


async def test_a_blocked_import_fails_with_the_preview_s_message(
    world: World,
) -> None:
    """The person reads the same reason the preview would have given."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE, b"title,code\nAlien,TOO LONG\n")
    await world.queue(ALICE, item)
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    failed = world.row(item)
    assert failed.status is ImportStatus.FAILED
    assert failed.failure is not None
    assert "Row 2" in failed.failure
    assert world.reporters[item.id].calls[-1] == ("fail", failed.failure)
    assert not world.store.files


async def test_one_failure_leaves_the_rest_to_run(world: World) -> None:
    """Each import has its own transactions."""
    await world.give_type(ALICE)
    broken = await world.upload(ALICE)
    good = await world.upload(ALICE)
    await world.queue(ALICE, broken, ImportOptions(item_type="missing"))
    await world.queue(ALICE, good)
    assert await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR) == 2
    assert world.row(broken).status is ImportStatus.FAILED
    assert world.row(good).status is ImportStatus.SUCCEEDED


async def test_an_import_whose_owner_is_gone_fails(world: World) -> None:
    """A disabled or deleted account imports nothing."""
    item = await world.upload(BOB)
    await world.queue(BOB, item)
    del world.accounts[BOB.id]
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert world.row(item).failure == (
        "The account that queued this import can no longer import."
    )


async def test_an_import_whose_file_is_gone_fails(world: World) -> None:
    """The file may have been removed by hand from the server."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    world.store.files.clear()
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert world.row(item).failure == (
        "The uploaded file is no longer stored. Upload it again."
    )


async def test_an_unexpected_error_is_not_shown_to_the_person(world: World) -> None:
    """Only domain messages are written for people."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)

    async def boom(owner_id: uuid.UUID, grants: frozenset[str] | None) -> Actor:
        raise RuntimeError("/var/lib/secret/path")

    world.actor_for = boom  # type: ignore[method-assign]
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert world.row(item).failure == "The operation failed unexpectedly."


async def test_an_import_left_running_by_a_stopped_worker_fails(
    world: World,
) -> None:
    """Runs never overlap, so a running import at the start was interrupted."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    world.row(item).start(NOW)
    assert await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR) == 0
    assert world.row(item).status is ImportStatus.FAILED
    assert world.row(item).failure is not None
    assert "server restarted" in world.row(item).failure  # type: ignore[operator]
    assert not world.store.files


async def test_an_interrupted_bundle_does_not_invite_running_it_again(
    world: World,
) -> None:
    """Its items have no key to be recognised by, so they would be added twice."""
    item = await world.upload(ALICE)
    row = world.row(item)
    row.kind = ImportKind.BUNDLE
    row.queue(None, None, NOW)
    row.start(NOW)
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert row.failure is not None
    assert "undo this import before" in row.failure
    assert row.can_undo


@pytest.mark.parametrize(
    ("key_field", "nothing_done", "advice"),
    [
        ("code", False, "Run it again"),
        (None, False, "undo this import before"),
        (None, True, "Run it again"),
    ],
)
async def test_an_interrupted_csv_is_run_again_only_if_nothing_doubles(
    world: World, key_field: str | None, nothing_done: bool, advice: str
) -> None:
    """Without a key column, the items added before it stopped are not recognised."""
    world.undoer.nothing_done = nothing_done
    item = await world.upload(ALICE)
    await world.queue(ALICE, item, replace(OPTIONS, key_field=key_field))
    world.row(item).start(NOW)
    await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert advice in (world.row(item).failure or "")


async def test_an_import_deleted_while_running_is_left_gone(world: World) -> None:
    """Finishing an import that no longer exists changes nothing."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    drain = world.drain()

    async def vanish(owner_id: uuid.UUID, grants: frozenset[str] | None) -> Actor:
        await world.repos.imports.delete(item.id)
        return ALICE

    world.actor_for = vanish  # type: ignore[method-assign]
    await drain.handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
    assert item.id not in world.repos.imports.imports  # type: ignore[attr-defined]


async def test_progress_is_kept_while_running(world: World) -> None:
    """Each snapshot lands on the import, for its owner to read."""
    item = await world.upload(ALICE)
    await world.queue(ALICE, item)
    world.row(item).start(NOW)
    record = RecordItemImportProgress(world.uow(), world.guard)
    await record.handle(
        RecordItemImportProgressCommand(import_id=item.id, snapshot=SNAPSHOT, now=NOW),
        SYSTEM_ACTOR,
    )
    assert (await world.get(ALICE, item)).item.progress == SNAPSHOT
    await world.repos.imports.delete(item.id)
    await record.handle(
        RecordItemImportProgressCommand(import_id=item.id, snapshot=SNAPSHOT, now=NOW),
        SYSTEM_ACTOR,
    )


async def test_pruning_removes_expired_files_but_not_waiting_ones(
    world: World,
) -> None:
    """A queued or running import is kept until it ends, however old."""
    idle = await world.upload(ALICE)
    waiting = await world.upload(ALICE)
    await world.queue(ALICE, waiting)
    fresh = await world.upload(BOB)
    world.row(fresh).expires_at = NOW + timedelta(days=3)
    removed = await PruneItemImports(world.uow(), world.guard, world.store).handle(
        PruneItemImportsCommand(before=NOW + timedelta(days=2)), SYSTEM_ACTOR
    )
    assert removed == 1
    assert idle.id not in world.repos.imports.imports  # type: ignore[attr-defined]
    assert (ALICE.id, idle.id) not in world.store.files
    assert (ALICE.id, waiting.id) in world.store.files
    found = await world.repos.imports.list_for_owner(scope=ContentFilter.everyone())
    assert {i.id for i in found} == {waiting.id, fresh.id}


async def test_pruning_an_ownerless_import_touches_no_file(world: World) -> None:
    """A row from before accounts has no file of its own to remove."""
    item = await world.upload(ALICE)
    world.row(item).owner_id = None
    removed = await PruneItemImports(world.uow(), world.guard, world.store).handle(
        PruneItemImportsCommand(before=NOW + timedelta(days=2)), SYSTEM_ACTOR
    )
    assert removed == 1
    assert (ALICE.id, item.id) in world.store.files


@pytest.mark.parametrize("order", list(SortOrder))
@pytest.mark.parametrize("sort", list(ItemImportSort))
async def test_the_list_pages_through_every_sort_key(
    world: World, sort: ItemImportSort, order: SortOrder
) -> None:
    """Following `next` visits each uploaded file once, for every key."""
    for _ in range(3):
        await world.upload(ALICE)
    await world.upload(BOB)
    use_case = ListItemImports(world.repos, world.guard)

    seen: list[uuid.UUID] = []
    query = ListItemImportsQuery(limit=2, sort=sort, order=order)
    while True:
        page = await use_case.handle(query, ALICE)
        assert page.total == 3
        seen.extend(view.item.id for view in page.items)
        if page.next is None:
            break
        query = ListItemImportsQuery(after=page.next, limit=2, sort=sort, order=order)

    assert len(seen) == len(set(seen)) == 3


# ---- undoing an import (#237) ----

MINE = ContentFilter.of(ALICE.id)


async def _drain(world: World) -> int:
    return await world.drain().handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)


async def _imported(world: World, *, key: str | None = None) -> ItemImport:
    """An import of Alice's that has finished."""
    await world.give_type(ALICE)
    item = await world.upload(ALICE)
    await world.queue(ALICE, item, replace(OPTIONS, key_field=key))
    await _drain(world)
    assert world.row(item).status is ImportStatus.SUCCEEDED, world.row(item).failure
    return item


async def _ask(
    world: World,
    item: ItemImport,
    actor: Actor = ALICE,
) -> ItemImportView:
    return await QueueImportUndo(world.uow(), world.guard, world.jobs).handle(
        QueueImportUndoCommand(import_id=item.id, now=NOW), actor
    )


async def test_an_undo_waits_its_turn_and_runs_as_its_owner(world: World) -> None:
    """It goes through the import queue, and its result is kept."""
    item = await _imported(world)
    bobs = await world.upload(BOB)
    await world.queue(BOB, bobs)
    requests = len(world.jobs.requests)
    view = await _ask(world, item)
    assert view.item.status is ImportStatus.UNDO_QUEUED
    assert view.ahead == 1
    assert world.jobs.requests[requests:] == [(ITEM_IMPORTS_JOB, ALICE.id)]
    world.undoer.result = TakenBack(outcome=UndoOutcome(items_removed=2))
    assert await _drain(world) == 2
    row = world.row(item)
    assert row.status is ImportStatus.UNDONE
    assert row.undo == UndoOutcome(items_removed=2)
    assert [(i, actor.id) for i, actor in world.undoer.undone] == [(item.id, ALICE.id)]


async def test_the_result_is_kept_for_as_long_as_deleted_items(world: World) -> None:
    """The file has gone; the record is what an undo is asked of."""
    row = world.row(await _imported(world))
    assert row.can_undo
    assert row.finished_at is not None
    assert row.expires_at == row.finished_at + RESULTS_KEPT
    assert not world.store.files


async def test_an_import_that_did_nothing_offers_no_undo(world: World) -> None:
    """Such as one whose rows were all there already."""
    world.undoer.nothing_done = True
    item = await _imported(world)
    with pytest.raises(InvalidImportStateError, match="did nothing"):
        await _ask(world, item)


async def test_someone_elses_import_cannot_be_undone(world: World) -> None:
    """It is not there for them."""
    item = await _imported(world)
    with pytest.raises(ImportNotFoundError):
        await _ask(world, item, BOB)


async def test_an_undo_that_fails_says_why_and_can_be_repeated(world: World) -> None:
    """The import reads as it did before."""
    item = await _imported(world)
    await _ask(world, item)
    world.undoer.result = RuntimeError("path/to/secret")
    await _drain(world)
    row = world.row(item)
    assert row.status is ImportStatus.SUCCEEDED
    assert row.undo_failure == "The operation failed unexpectedly."
    assert row.can_undo


async def test_an_undo_cut_short_is_taken_up_again(world: World) -> None:
    """By the next run of the worker, without being asked for."""
    item = await _imported(world)
    await _ask(world, item)
    world.row(item).start(NOW)
    assert await _drain(world) == 1
    assert world.row(item).status is ImportStatus.UNDONE


async def test_an_import_being_undone_is_neither_removed_nor_pruned(
    world: World,
) -> None:
    """Its record says what is left to do."""
    item = await _imported(world)
    await _ask(world, item)
    with pytest.raises(InvalidImportStateError, match="being undone"):
        await DeleteItemImport(world.uow(), world.guard, world.store).handle(
            ItemImportQuery(import_id=item.id), ALICE
        )
    later = world.row(item).expires_at + RESULTS_KEPT
    pruned = await PruneItemImports(world.uow(), world.guard, world.store).handle(
        PruneItemImportsCommand(before=later), SYSTEM_ACTOR
    )
    assert pruned == 0


def _source_link(entity: uuid.UUID, key: str, source: str) -> SourceLink:
    return SourceLink.create(
        owner_id=ALICE.id,
        source=source,
        kind=EntityKind.ITEM,
        key=key,
        entity_id=entity,
        fields={"name": "new", "tags": "new", "attributes.code": "same"},
    )


async def test_a_later_import_s_link_to_what_went_is_forgotten(world: World) -> None:
    """Though this import kept no links, having no key column."""
    item = await _imported(world)
    gone = uuid.uuid7()
    await world.repos.links.add(_source_link(gone, "g", "csv:signature:code"))
    world.undoer.result = TakenBack(outcome=UndoOutcome(), gone=frozenset({gone}))
    await _ask(world, item)
    await _drain(world)
    assert await world.repos.links.list_for_entities([gone], scope=MINE) == []
    assert world.reporters[item.id].calls[-1] == ("done",)


async def test_a_row_restored_by_the_import_is_deleted_again(world: World) -> None:
    """The link goes back to what the person had deleted, so it stays left out."""
    item = await _imported(world, key="code")
    deleted, restored = uuid.uuid7(), uuid.uuid7()
    link = _source_link(deleted, "k", "csv:signature:code")
    link.record_import(restored, {"name": "x"})
    link.record_import(restored, {"name": "y"})
    await world.repos.links.add(link)
    world.undoer.result = TakenBack(outcome=UndoOutcome(), gone=frozenset({restored}))
    await _ask(world, item)
    await _drain(world)
    [found] = await world.repos.links.list_for_entities([deleted], scope=MINE)
    assert (found.key, found.replaced_id) == ("k", None)


async def test_the_import_forgets_what_it_took_back(world: World) -> None:
    """So a corrected file adds the rows again, and brings changes again."""
    item = await _imported(world, key="code")
    gone, changed = uuid.uuid7(), uuid.uuid7()
    csv, other = "csv:signature:code", "csv:signature:name"
    links = world.repos.links
    for link in (
        _source_link(gone, "g", csv),
        _source_link(gone, "g", other),
        _source_link(changed, "c", csv),
        _source_link(changed, "c", other),
    ):
        await links.add(link)
    world.undoer.result = TakenBack(
        outcome=UndoOutcome(),
        gone=frozenset({gone}),
        reverted={changed: {"name": "Old", "tags": None}},
    )
    await _ask(world, item)
    await _drain(world)
    assert await links.list_for_entities([gone], scope=MINE) == []
    mine, theirs = [
        await links.get_by_key(source, EntityKind.ITEM, "c", scope=MINE)
        for source in (csv, other)
    ]
    assert mine is not None
    assert mine.fields == {"name": value_hash("Old"), "attributes.code": "same"}
    # Another source's idea of the item is not this import's to change.
    assert theirs is not None
    assert theirs.fields["name"] == "new"
