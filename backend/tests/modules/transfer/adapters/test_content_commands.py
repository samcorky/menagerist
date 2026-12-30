"""`content import`, `imports`, `undo` and `export`, over the in-memory world.

Beside the transfer tests for their shared world; the commands live in
`entrypoints/cli/content.py`. The real import use cases run: only the bundle plan
and the export's stream are stand-ins, and the Postgres test covers their wiring.
"""

import io
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import pytest
from rich.console import Console

from app.entrypoints.cli import content, content_views
from app.modules.identity.domain.errors import UserNotFoundError
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.table_archives import InMemoryTableArchives
from app.modules.transfer.application.bundle_archives import StoredBundlePlan
from app.modules.transfer.application.item_import import PlanItemImport
from app.modules.transfer.application.mapping_fit import FitMappings
from app.modules.transfer.application.saved_mappings import ListSavedMappings
from app.modules.transfer.application.stored_imports import (
    DeleteItemImport,
    FitStoredMappings,
    GetItemImport,
    ListItemImports,
    PlanStoredItemImport,
    QueueImportUndo,
    QueueItemImport,
    TableUploads,
    UploadItemImport,
)
from app.modules.transfer.domain.bundle import BundleItemType
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.item_import import ImportOutcome, ImportStatus
from app.modules.transfer.domain.plan import (
    Plan,
    PlanAction,
    PlanBlocker,
    PlannedEntity,
)
from app.modules.transfer.domain.saved_mapping import MappingSettings, SavedMapping
from app.modules.transfer.domain.tabular import ColumnMapping
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.job_queue import InMemoryJobQueue

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from pathlib import Path

    from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
        InMemoryItemImportRepository,
    )
    from app.modules.transfer.domain.item_import import ItemImport
    from app.platform.cli_output import Report
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
KEEP = timedelta(hours=24)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {"type": "string", "title": "Code", "x-menagerist": {"kind": "text"}}
    },
}
CSV = b"title,code\nAlien #1,A1\nAlien #2,A2\n"
COLUMNS = (
    ColumnMapping(column="title", target="name"),
    ColumnMapping(column="code", target="code"),
)


class World:
    """One instance's imports, files and worker queue, and stand-ins to set."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.repos = shared.transfer_repos
        self.store = InMemoryImportFileStore()
        self.archives = InMemoryTableArchives(self.store)
        self.uploads = TableUploads(self.store, self.archives, 1_000_000)
        self.jobs = InMemoryJobQueue()
        self.guard = InMemoryAccessGuard()
        self.bundle_plan: StoredBundlePlan | None = None
        self.exported: list[bytes] = []
        self.export_fails = False

    def build(self, actor: Actor) -> content.Transfer:
        """The commands' use cases, over the shared in-memory repositories."""
        targets = self.shared.targets(actor)
        repos, guard = self.repos, self.guard

        def uow() -> Any:  # noqa: ANN401
            return create_in_memory_transfer_uow(repos)

        world = self

        class _BundlePlan:
            async def handle(self, query: object, actor: Actor) -> StoredBundlePlan:
                assert world.bundle_plan is not None
                return world.bundle_plan

        class _Export:
            async def handle(self, query: object, actor: Actor) -> AsyncIterator[bytes]:
                world.exported.append(b"asked")
                return world.stream()

        return content.Transfer(
            actor=actor,
            upload=UploadItemImport(uow(), guard, self.store, self.archives, KEEP),
            delete=DeleteItemImport(uow(), guard, self.store),
            get=GetItemImport(repos, guard),
            imports=ListItemImports(repos, guard),
            plan_csv=PlanStoredItemImport(
                repos,
                guard,
                self.uploads,
                PlanItemImport(repos, guard, targets.presets, targets.graph),
            ),
            plan_bundle=cast("Any", _BundlePlan()),
            fit=FitStoredMappings(
                repos, guard, self.uploads, FitMappings(guard, targets.graph)
            ),
            mappings=ListSavedMappings(repos, guard),
            queue=QueueItemImport(uow(), guard, self.jobs),
            undo=QueueImportUndo(uow(), guard, self.jobs),
            export=cast("Any", _Export()),
        )

    async def stream(self) -> AsyncIterator[bytes]:
        """What the export writes: two pieces, or one and then a failure."""
        yield b"PK-first-"
        if self.export_fails:
            raise RuntimeError("the disk went away")
        yield b"second"

    async def give_type(self) -> None:
        """Give Alice the item type the CSVs import into."""
        await self.shared.targets(ALICE).graph.create_item_type(
            BundleItemType(
                ref="signature",
                slug="signature",
                label="Signature",
                attributes_schema=SCHEMA,
            ),
            {},
        )

    async def save_mapping(self, name: str = "Signed") -> None:
        """A saved mapping for the CSVs' two columns."""
        await self.repos.mappings.add(
            SavedMapping.create(
                owner_id=ALICE.id,
                name=name,
                item_type="signature",
                settings=MappingSettings(mapping=COLUMNS),
            )
        )

    def rows(self) -> list[ItemImport]:
        """Every stored import."""
        return list(
            cast("InMemoryItemImportRepository", self.repos.imports).imports.values()
        )


@pytest.fixture
def world(shared: Shared, monkeypatch: pytest.MonkeyPatch) -> World:
    """Alice's world, with the commands built over it; nobody else exists."""
    built = World(shared)

    @asynccontextmanager
    async def transfer(username: str) -> AsyncIterator[content.Transfer]:
        if username != "alice":
            raise UserNotFoundError("That account does not exist.")
        yield built.build(ALICE)

    monkeypatch.setattr(content, "transfer", transfer)
    return built


@pytest.fixture
async def ready(world: World) -> World:
    """The item type and a saved mapping that fits the CSVs."""
    await world.give_type()
    await world.save_mapping()
    return world


def _csv(tmp_path: Path, data: bytes = CSV) -> Path:
    path = tmp_path / "signed.csv"
    path.write_bytes(data)
    return path


def _value(report: Report) -> dict[str, Any]:
    assert isinstance(report.value, dict)
    return report.value


def _fails(run: Callable[[], object], capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as stopped:
        run()
    assert stopped.value.code == 1
    return capsys.readouterr().err


def test_a_csv_is_planned_shown_and_queued(ready: World, tmp_path: Path) -> None:
    """With the mapping that fits; the worker is asked to run it."""
    row = _value(
        content.import_file(_csv(tmp_path), username="alice", item_type="signature")
    )
    assert row["status"] == "queued"
    assert row["filename"] == "signed.csv"
    [stored] = ready.rows()
    assert stored.status is ImportStatus.QUEUED
    assert stored.options is not None
    assert stored.options.mapping == COLUMNS
    assert ready.jobs.requests


def test_a_named_mapping_is_used(ready: World, tmp_path: Path) -> None:
    """Even when another fits too."""
    content._run(ready.save_mapping("Other"))
    content.import_file(
        _csv(tmp_path), username="alice", item_type="signature", mapping="Other"
    )
    assert ready.rows()[0].status is ImportStatus.QUEUED


def test_a_csv_needs_its_type_and_a_mapping(
    ready: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refused plainly, and the uploaded file is not left behind."""
    path = _csv(tmp_path)
    assert "--item-type" in _fails(
        lambda: content.import_file(path, username="alice"), capsys
    )
    assert "no saved mapping called 'Nope'" in _fails(
        lambda: content.import_file(
            path, username="alice", item_type="signature", mapping="Nope"
        ),
        capsys,
    )
    other = _csv(tmp_path, b"something,else\n1,2\n")
    assert "No saved mapping fits" in _fails(
        lambda: content.import_file(other, username="alice", item_type="signature"),
        capsys,
    )
    assert ready.rows() == []


def test_declining_forgets_the_upload(
    ready: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is queued and nothing is kept."""
    from app.platform import cli_progress

    def no(question: str, *, assume_yes: bool = False) -> None:
        raise SystemExit("Cancelled.")

    monkeypatch.setattr(cli_progress, "confirm", no)
    with pytest.raises(SystemExit, match="Cancelled"):
        content.import_file(_csv(tmp_path), username="alice", item_type="signature")
    assert ready.rows() == []


def test_unknown_account_and_missing_file(
    ready: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each says why."""
    assert "does not exist" in _fails(
        lambda: content.import_file(_csv(tmp_path), username="bob", item_type="x"),
        capsys,
    )
    assert "is not a file" in _fails(
        lambda: content.import_file(tmp_path / "nope.csv", username="alice"), capsys
    )


def _bundle(tmp_path: Path) -> Path:
    path = tmp_path / "menagerist.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("bundle.json", "{}")
    return path


def _plan(*, blocked: bool = False) -> StoredBundlePlan:
    return StoredBundlePlan(
        plan=Plan(
            bundle_id="b",
            entities=(
                PlannedEntity(
                    kind=EntityKind.ITEM, ref="a", label="A", action=PlanAction.CREATE
                ),
                PlannedEntity(
                    kind=EntityKind.ITEM_TYPE,
                    ref="t",
                    label="T",
                    action=PlanAction.UNCHANGED,
                ),
            ),
            blockers=(PlanBlocker(code="newer", reason="Made by a newer version."),)
            if blocked
            else (),
        ),
        files=2,
        files_size=10,
    )


def test_an_exported_file_is_queued_as_a_bundle(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No type or mapping asked for; the plan is shown first."""
    world.bundle_plan = _plan()
    row = _value(content.import_file(_bundle(tmp_path), username="alice", yes=True))
    assert row["kind"] == "bundle"
    assert row["status"] == "queued"
    assert world.rows()[0].options is None
    assert "Items: 1 added" in capsys.readouterr().out.splitlines()


def test_a_blocked_plan_imports_nothing(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reason is shown, and the upload forgotten."""
    world.bundle_plan = _plan(blocked=True)
    with pytest.raises(SystemExit):
        content.import_file(_bundle(tmp_path), username="alice", yes=True)
    captured = capsys.readouterr()
    assert "Made by a newer version." in captured.out
    assert "Nothing was imported." in captured.err
    assert world.rows() == []


def _finish_on_first_wait(
    world: World, monkeypatch: pytest.MonkeyPatch, *, fail: bool = False
) -> None:
    """Stand in for the worker: the import ends while the command waits."""

    async def wait() -> None:
        [stored] = world.rows()
        now = datetime.now(UTC)
        stored.start(now)
        if fail:
            stored.fail("Row 2 has no name.", now, KEEP)
        else:
            stored.succeed(ImportOutcome(items_added=2, connections_added=0), now, KEEP)

    monkeypatch.setattr(content, "_pause", wait)


def test_follow_waits_for_the_worker(
    ready: World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A line per change when piped; how it ended, exit 0."""
    _finish_on_first_wait(ready, monkeypatch)
    report = content.import_file(
        _csv(tmp_path), username="alice", item_type="signature", follow=True
    )
    assert report.exit_code == 0
    assert _value(report)["items_added"] == 2
    lines = capsys.readouterr().out.splitlines()
    assert "queued" in lines
    assert "done" in lines


def test_follow_exits_1_when_the_import_fails(
    ready: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the reason."""
    _finish_on_first_wait(ready, monkeypatch, fail=True)
    report = content.import_file(
        _csv(tmp_path), username="alice", item_type="signature", follow=True
    )
    assert report.exit_code == 1
    assert _value(report)["failure"] == "Row 2 has no name."


def test_imports_lists_and_shows_one(
    ready: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Newest first; one by its id; `--follow` needs an id."""
    queued = _value(
        content.import_file(_csv(tmp_path), username="alice", item_type="signature")
    )
    listed = content.imports(username="alice").value
    assert isinstance(listed, list)
    assert [row["id"] for row in listed] == [queued["id"]]
    one = content.imports(username="alice", id=uuid.UUID(queued["id"]))
    assert _value(one)["status"] == "queued"
    assert "--follow needs --id" in _fails(
        lambda: content.imports(username="alice", follow=True), capsys
    )


def test_undo_queues_a_finished_import(
    ready: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once it has finished; before, it is refused as the page refuses it."""
    _finish_on_first_wait(ready, monkeypatch)
    queued = _value(
        content.import_file(
            _csv(tmp_path), username="alice", item_type="signature", follow=True
        )
    )
    [stored] = ready.rows()
    stored.undoable = True
    report = content.undo(username="alice", id=uuid.UUID(queued["id"]), yes=True)
    assert _value(report)["status"] == "undo_queued"


def test_undo_of_an_unfinished_import_is_refused(
    ready: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Plainly, exit 1."""
    queued = _value(
        content.import_file(_csv(tmp_path), username="alice", item_type="signature")
    )
    assert _fails(
        lambda: content.undo(username="alice", id=uuid.UUID(queued["id"]), yes=True),
        capsys,
    )


def test_export_writes_the_whole_zip(world: World, tmp_path: Path) -> None:
    """Every piece, and nothing left beside it."""
    output = tmp_path / "out.zip"
    report = content.export(output, username="alice")
    assert output.read_bytes() == b"PK-first-second"
    assert _value(report) == {"path": str(output), "size": 15}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.zip"]


def test_a_failed_export_leaves_the_old_file(world: World, tmp_path: Path) -> None:
    """The half-written zip is removed; an earlier one is untouched."""
    output = tmp_path / "out.zip"
    output.write_bytes(b"old")
    world.export_fails = True
    with pytest.raises(RuntimeError):
        content.export(output, username="alice")
    assert output.read_bytes() == b"old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.zip"]


def _draw(renderer: Any, value: object, *, ascii_only: bool = False) -> str:  # noqa: ANN401
    if ascii_only:
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
        renderer(Console(file=stream, width=100, color_system=None), value)
        stream.flush()
        return raw.getvalue().decode("ascii")
    out = io.StringIO()
    renderer(Console(file=out, width=100, highlight=False), value)
    return out.getvalue()


ROW: dict[str, Any] = {
    "id": "01a2b3c4-0000-7000-8000-000000000001",
    "filename": "signed.csv",
    "kind": "csv",
    "status": "succeeded",
    "size": 2048,
    "created_at": "2026-12-30T10:00:00+00:00",
    "finished_at": "2026-12-30T10:01:00+00:00",
    "ahead": None,
    "percent": 100,
    "message": None,
    "items_added": 2,
    "items_updated": 1,
    "items_deleted": None,
    "connections_added": None,
    "files_added": None,
    "files_refused": None,
    "failure": None,
    "undoable": True,
    "undo_failure": None,
    "items_removed": None,
}


@pytest.mark.parametrize("ascii_only", [False, True])
def test_the_views_show_what_happened(ascii_only: bool) -> None:
    """A plan, an import, a list and an export, on any console."""
    plan = content.plan_summary(_plan(blocked=True).plan, files=2)
    shown = _draw(content_views.render_plan, plan, ascii_only=ascii_only)
    assert "1 added" in shown
    assert "Made by a newer version." in shown
    assert "Nothing to import" in _draw(
        content_views.render_plan, {"changes": {}, "blockers": [], "files": None}
    )
    done = _draw(content_views.render_import, ROW, ascii_only=ascii_only)
    assert "Imported" in done
    assert "Items added" in done
    failed = {**ROW, "status": "failed", "failure": "Row 2 has no name."}
    assert "Row 2 has no name." in _draw(content_views.render_import, failed)
    undo = {**ROW, "status": "succeeded", "undo_failure": "Locked."}
    assert "The undo failed" in _draw(content_views.render_import, undo)
    listed = _draw(
        content_views.render_imports("Imports"), [ROW], ascii_only=ascii_only
    )
    assert ROW["id"] in listed
    assert "No imports." in _draw(content_views.render_imports("Imports"), [])
    exported = _draw(
        content_views.render_export,
        {"path": "out.zip", "size": 2048},
        ascii_only=ascii_only,
    )
    assert "2.0 KiB" in exported or "2 KiB" in exported


def test_the_plan_piped() -> None:
    """One line per kind, then each reason it cannot be imported."""
    plan = content.plan_summary(_plan(blocked=True).plan, files=2)
    assert content_views.plain_plan(plan).splitlines() == [
        "Items: 1 added",
        "Item types: 1 unchanged",
        "Pictures and files: 2",
        "Cannot import: Made by a newer version.",
    ]


def test_progress_lines() -> None:
    """Status, then percent while working, then the step."""
    running = {**ROW, "status": "running", "percent": 40, "message": "Adding items"}
    assert content_views.progress_line(running) == "running - 40% - Adding items"
    waiting = {**ROW, "status": "queued", "ahead": 2, "percent": None}
    assert content_views.progress_line(waiting) == "queued - 2 ahead"
