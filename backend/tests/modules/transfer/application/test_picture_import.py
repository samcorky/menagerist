"""A CSV zipped with its pictures: matched by name, previewed, then attached."""

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from app.entrypoints.api.shared.bridges.example_targets import in_memory_cover_stores
from app.entrypoints.api.shared.bridges.transfer_media import (
    MediaPackSource,
    MediaPackTarget,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.transfer.adapters.persistence.in_memory_import_undoer import (
    InMemoryImportUndoer,
)
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.in_memory_web_files import InMemoryWebFiles
from app.modules.transfer.adapters.storage.table_archives import InMemoryTableArchives
from app.modules.transfer.application import picture_attacher
from app.modules.transfer.application.item_import import (
    IMPORT_PHASES,
    LINK_IMPORT_PHASES,
    PICTURE_IMPORT_PHASES,
    ImportItems,
    InspectItemImport,
    ItemImportInspection,
    PlanItemImport,
)
from app.modules.transfer.application.picture_attacher import PictureAttacher
from app.modules.transfer.application.stored_imports import (
    InspectStoredImportQuery,
    InspectStoredItemImport,
    PlanStoredItemImport,
    QueueItemImport,
    QueueItemImportCommand,
    RunQueuedImports,
    RunQueuedImportsCommand,
    StoredImportCommand,
    TableUploads,
    UploadItemImport,
    UploadItemImportCommand,
)
from app.modules.transfer.domain.bundle import BundleItemType
from app.modules.transfer.domain.errors import (
    InvalidImportFileError,
    InvalidImportStateError,
)
from app.modules.transfer.domain.item_import import (
    ImportKind,
    ImportOptions,
    ImportOutcome,
    ImportStatus,
    ItemImport,
)
from app.modules.transfer.domain.tabular import (
    ColumnMapping,
    ExtraField,
    ExtraFieldKind,
)
from app.modules.transfer.ports.web_files import WebFile
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.job_queue import InMemoryJobQueue
from app.shared_kernel.progress import RecordingProgress

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.modules.transfer.domain.plan import Plan
    from app.shared_kernel.progress import ProgressReporter
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)


def _schema(*sets: str) -> dict[str, Any]:
    """A type with a code and the sets of pictures named."""
    return {
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "title": "Code",
                "x-menagerist": {"kind": "text"},
            },
            **{
                key: {
                    "type": "null",
                    "title": key.title(),
                    "x-menagerist": {"kind": "media"},
                }
                for key in sets
            },
        },
    }


PICTURES = {
    "photos/Alien.jpg": b"alien cover",
    "photos/back.txt": b"alien back",
    "photos/spine; left.txt": b"alien spine",
    "brazil.jpg": b"brazil",
}
CSV = """title,code,cover,pictures,scans
Alien,A1,alien.jpg,back.txt,spine; left.txt
Brazil,B1,brazil.jpg,,brazil.jpg
"""
TITLE = ColumnMapping(column="title", target="name")
COVER = ColumnMapping(column="cover", target="$cover")
MAPPING = (
    TITLE,
    ColumnMapping(column="code", target="code"),
    COVER,
    ColumnMapping(column="pictures", target="$files"),
    ColumnMapping(column="scans", target="scans"),
)


def _options(changes: dict[str, Any]) -> ImportOptions:
    return ImportOptions(
        **{
            "item_type": "disc",
            "mapping": MAPPING,
            "list_separator": ";",
            "key_field": "code",
            **changes,
        }
    )


def _zip(table: str, files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("discs.csv", table)
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


class World:
    """One person importing zips into an item type of theirs."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.repos = shared.transfer_repos
        self.targets = shared.targets(ALICE)
        self.store = InMemoryImportFileStore()
        self.archives = InMemoryTableArchives(self.store)
        self.max_bytes = 100_000
        self.storage: MediaStoragePort = InMemoryMediaStorage()
        self.stores = in_memory_cover_stores(shared.media_repos, shared.graph_repos)
        self.progress = RecordingProgress()
        self.max_file = 100
        self.removes_location = False
        # Set to let the import fetch web addresses.
        self.web: InMemoryWebFiles | None = None

    async def _removes_location(self) -> bool:
        return self.removes_location

    async def give_type(self, slug: str, *sets: str) -> None:
        """Give the person an item type with sets of pictures."""
        await self.targets.graph.create_item_type(
            BundleItemType(
                ref=slug, slug=slug, label=slug, attributes_schema=_schema(*sets)
            ),
            {},
        )

    def _uploads(self) -> TableUploads:
        return TableUploads(
            self.store, self.archives, self.max_bytes, fetch_links=self.web is not None
        )

    def _source(self) -> MediaPackSource:
        return MediaPackSource(self.stores, ALICE, storage=self.storage, access=GUARD)

    async def upload(
        self,
        table: str = CSV,
        files: dict[str, bytes] | None = None,
        *,
        data: bytes | None = None,
        kind: ImportKind = ImportKind.BUNDLE,
    ) -> ItemImport:
        """Upload a zip, as the kind its type says."""
        if data is None:
            data = _zip(table, PICTURES if files is None else files)
        return await UploadItemImport(
            create_in_memory_transfer_uow(self.repos),
            GUARD,
            self.store,
            self.archives,
            timedelta(hours=24),
            1_000_000,
        ).handle(
            UploadItemImportCommand(
                filename="discs.zip", chunks=_chunks(data), now=NOW, kind=kind
            ),
            ALICE,
        )

    async def inspect(self, item: ItemImport) -> ItemImportInspection:
        """Describe an upload."""
        inspect = InspectItemImport(GUARD, self.targets.presets, self.targets.graph)
        return await InspectStoredItemImport(
            self.repos, GUARD, self._uploads(), inspect
        ).handle(InspectStoredImportQuery(import_id=item.id, item_type="disc"), ALICE)

    async def plan(self, item: ItemImport, **changes: Any) -> Plan:  # noqa: ANN401
        """Preview an upload."""
        plan = PlanItemImport(
            self.repos, GUARD, self.targets.presets, self.targets.graph
        )
        return await PlanStoredItemImport(
            self.repos, GUARD, self._uploads(), plan
        ).handle(
            StoredImportCommand(import_id=item.id, options=_options(changes)), ALICE
        )

    async def actor_for(
        self, owner_id: uuid.UUID, grants: frozenset[str] | None
    ) -> Actor | None:
        """The account, as `ImportActors` answers."""
        return ALICE

    def _importer(
        self, actor: Actor, progress: ProgressReporter, run_id: uuid.UUID
    ) -> ImportItems:
        target = MediaPackTarget(
            self.stores,
            actor,
            storage=self.storage,
            max_size=self.max_file,
            removes_location=self._removes_location,
            access=GUARD,
        )
        return ImportItems(
            create_in_memory_transfer_uow(self.repos),
            GUARD,
            self.targets.presets,
            self.targets.graph,
            progress,
            attacher=PictureAttacher(target, self._source(), self.web),
        )

    async def run(self, item: ItemImport, **changes: Any) -> ItemImport:  # noqa: ANN401
        """Queue an upload and let the worker import it."""
        await QueueItemImport(
            create_in_memory_transfer_uow(self.repos), GUARD, InMemoryJobQueue()
        ).handle(
            QueueItemImportCommand(
                import_id=item.id, options=_options(changes), now=NOW
            ),
            ALICE,
        )
        self.progress = RecordingProgress()
        await RunQueuedImports(
            lambda: create_in_memory_transfer_uow(self.repos),
            GUARD,
            self.store,
            self._uploads(),
            self,
            self._importer,
            lambda _actor, _progress, _run_id: Mock(),
            lambda _actor, _progress: Mock(),
            InMemoryImportUndoer(),
            lambda _: self.progress,
            timedelta(days=30),
        ).handle(RunQueuedImportsCommand(), SYSTEM_ACTOR)
        done = await self.repos.imports.get(item.id, scope=ContentFilter.everyone())
        assert done is not None
        return done

    async def outcome(self, item: ItemImport, **changes: Any) -> ImportOutcome:  # noqa: ANN401
        """Import an upload that works."""
        done = await self.run(item, **changes)
        assert done.outcome is not None, done.failure
        return done.outcome

    async def files(self) -> dict[str, list[tuple[str, bool, str | None]]]:
        """Each item's files: name, whether it is the cover, and its set."""
        nodes = await self.shared.graph_repos.nodes.list(
            scope=ContentFilter.of(ALICE.id), after=None, limit=50
        )
        found: dict[str, list[tuple[str, bool, str | None]]] = {}
        for node in nodes:
            listed = await self._source().list_files(
                item_ids=[node.id], connection_ids=[]
            )
            found[node.name] = [(f.filename, f.cover, f.field_key) for f in listed]
        return found


@pytest.fixture
async def world(shared: Shared) -> World:
    """A person with the item type and nothing in it."""
    made = World(shared)
    await made.give_type("disc", "scans")
    return made


async def test_the_zip_is_told_apart_from_an_export(world: World) -> None:
    """Both are uploaded as a zip; the answer says which way to go on."""
    assert (await world.upload()).kind is ImportKind.CSV_ZIP
    other = await world.upload(data=b"PK not one of ours")
    assert other.kind is ImportKind.BUNDLE


async def test_the_columns_of_names_are_suggested(world: World) -> None:
    """Cover and Pictures by their usual names, and a set by its own."""
    found = await world.inspect(await world.upload())
    assert found.files == 4
    targets = [m.target for m in found.suggested_mapping]
    assert targets == ["name", "code", "$cover", "$files", "scans"]
    assert all(field.importable for field in found.fields)


async def test_each_picture_target_is_suggested_once(world: World) -> None:
    """A second column called something similar is left for the person."""
    found = await world.inspect(await world.upload("title,photo,image\nA,b,c\n"))
    assert [m.target for m in found.suggested_mapping] == ["name", "$cover", None]


async def test_a_csv_on_its_own_offers_no_pictures(world: World) -> None:
    """There is nothing for the names to be found in."""
    item = await world.upload(data=CSV.encode(), kind=ImportKind.CSV)
    found = await world.inspect(item)
    assert found.files is None
    targets = [m.target for m in found.suggested_mapping]
    assert targets == ["name", "code", None, None, None]
    scans = next(f for f in found.fields if f.key == "scans")
    assert not scans.importable
    assert "Zip the CSV" in (scans.reason or "")
    with pytest.raises(InvalidImportFileError, match="Zip the CSV"):
        await world.plan(item)


async def test_pictures_go_on_their_items(world: World) -> None:
    """As cover, loose files and a set; one file can be the cover and in a set."""
    item = await world.upload()
    plan = await world.plan(item)
    assert plan.ready
    assert plan.pictures is not None
    assert (plan.pictures.files, plan.pictures.unused) == (4, 0)
    assert plan.pictures.files_size == sum(map(len, PICTURES.values()))
    assert plan.pictures.problems == ()

    outcome = await world.outcome(item)

    assert (outcome.items_added, outcome.files_added) == (2, 4)
    assert outcome.files_refused == 0
    assert await world.files() == {
        "Alien": [
            ("Alien.jpg", True, None),
            ("back.txt", False, None),
            ("spine; left.txt", False, "scans"),
        ],
        "Brazil": [("brazil.jpg", True, "scans")],
    }
    assert world.progress.calls[0] == ("begin", PICTURE_IMPORT_PHASES)
    started = [call[1] for call in world.progress.calls if call[0] == "start"]
    assert started == ["read", "check", "verify", "add", "files"]


async def test_a_missing_picture_does_not_stop_the_import(world: World) -> None:
    """The preview lists it, the item is added, and the result says so again."""
    table = "title,cover\nA,alien.jpg\nB,brasil.jpg\nC,alien.jpg;brazil.jpg\n"
    options: dict[str, Any] = {"mapping": (TITLE, COVER), "key_field": None}
    item = await world.upload(table)
    plan = await world.plan(item, **options)
    assert plan.ready
    assert plan.pictures is not None
    assert (plan.pictures.files, plan.pictures.unused) == (1, 3)
    assert [(p.row, p.column, p.name, p.message) for p in plan.pictures.problems] == [
        (3, "Cover", "brasil.jpg", "it is not in the zip"),
        (4, "Cover", "alien.jpg;brazil.jpg", "a cover is one picture"),
    ]

    outcome = await world.outcome(item, **options)

    assert (outcome.items_added, outcome.files_added) == (3, 1)
    assert outcome.files_refused == 2
    assert outcome.refused[0].reason == "Row 3, Cover: it is not in the zip."


async def test_a_row_you_leave_out_is_not_read_for_pictures(world: World) -> None:
    """What a left-out row names is not looked for, so it cannot stop anything."""
    table = "title,cover\nA,alien.jpg\nB,brasil.jpg\n"
    options: dict[str, Any] = {
        "mapping": (TITLE, COVER),
        "key_field": None,
        "leave_out": ("row-3",),
    }
    item = await world.upload(table)

    plan = await world.plan(item, **options)
    outcome = await world.outcome(item, **options)

    assert plan.pictures is not None
    assert (plan.pictures.files, plan.pictures.problems) == (1, ())
    assert (outcome.items_added, outcome.files_added, outcome.files_refused) == (
        1,
        1,
        0,
    )


async def test_importing_again_adds_only_what_is_new(world: World) -> None:
    """Files already there are not repeated, and the cover stays as it is."""
    await world.outcome(await world.upload())
    table = CSV.replace("A1,alien.jpg", "A1,new.jpg")
    files = {**PICTURES, "new.jpg": b"another cover"}
    outcome = await world.outcome(await world.upload(table, files))
    assert (outcome.items_added, outcome.files_added) == (0, 1)
    found = await world.files()
    assert found["Alien"][0] == ("Alien.jpg", True, None)
    assert found["Alien"][-1] == ("new.jpg", False, None)
    assert len(found["Brazil"]) == 1


def _photo() -> bytes:
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (51.0, 30.0, 26.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 10, 20)).save(buffer, "JPEG", exif=exif.tobytes())
    return buffer.getvalue()


async def test_a_photo_stored_without_its_position_is_known(world: World) -> None:
    """Taking it out changes the checksum, so that is worked out again."""
    world.max_file = 5000
    world.removes_location = True
    files = {**PICTURES, "brazil.jpg": _photo()}
    assert (await world.outcome(await world.upload(files=files))).files_added == 4
    assert (await world.outcome(await world.upload(files=files))).files_added == 0


async def test_another_picture_of_the_same_name_and_size_is_added(
    world: World,
) -> None:
    """Two plain scans are often the same size."""
    await world.outcome(await world.upload())
    changed = {**PICTURES, "brazil.jpg": b"BRAZIL"}
    outcome = await world.outcome(await world.upload(files=changed))
    assert outcome.files_added == 1
    assert (await world.files())["Brazil"] == [
        ("brazil.jpg", True, "scans"),
        ("brazil.jpg", False, "scans"),
    ]


async def test_a_file_the_item_has_can_become_its_cover(world: World) -> None:
    """Mapping the column again as the cover needs no second copy."""
    world.max_file = 5000
    files = {"alien.jpg": _photo()}
    table = "title,code,cover\nAlien,A1,alien.jpg\n"
    as_file = ColumnMapping(column="cover", target="$files")
    await world.outcome(
        await world.upload(table, files), mapping=(*MAPPING[:2], as_file)
    )
    assert await world.files() == {"Alien": [("alien.jpg", False, None)]}
    outcome = await world.outcome(await world.upload(table, files), mapping=MAPPING[:3])
    assert (outcome.files_added, outcome.files_refused) == (0, 0)
    assert await world.files() == {"Alien": [("alien.jpg", True, None)]}


async def test_a_file_the_item_has_still_goes_in_a_set(world: World) -> None:
    """Being loose on the item is not being in the set."""
    table = "title,code,scans\nAlien,A1,alien.jpg\n"
    loose = ColumnMapping(column="scans", target="$files")
    await world.outcome(await world.upload(table), mapping=(*MAPPING[:2], loose))
    mapping = (*MAPPING[:2], MAPPING[4])
    assert (
        await world.outcome(await world.upload(table), mapping=mapping)
    ).files_added == 1
    assert (
        await world.outcome(await world.upload(table), mapping=mapping)
    ).files_added == 0


async def test_items_stay_added_when_their_files_cannot_be_read(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token may add items without being allowed to see files."""
    monkeypatch.setattr(
        MediaPackSource, "list_files", AsyncMock(side_effect=PermissionError)
    )
    outcome = await world.outcome(await world.upload())
    assert (outcome.items_added, outcome.files_added) == (2, 0)
    assert outcome.files_refused == 4
    # With no picture named there is nothing to look up.
    bare = "title,code,cover\nCube,C1,\n"
    outcome = await world.outcome(await world.upload(bare), mapping=MAPPING[:3])
    assert (outcome.items_added, outcome.files_refused) == (1, 0)


async def test_a_cover_has_to_be_a_picture(world: World) -> None:
    """A document has nothing to show on a card."""
    item = await world.upload("title,cover\nA,back.txt\n")
    plan = await world.plan(item, mapping=(TITLE, COVER), key_field=None)
    assert plan.pictures is not None
    (problem,) = plan.pictures.problems
    assert problem.message == "a cover has to be a picture"


async def test_a_missing_cover_with_a_separator_in_its_name(world: World) -> None:
    """It is one name that is not there, not several."""
    item = await world.upload("title,cover\nA,Crosby; Stills.jpg\n")
    plan = await world.plan(item, mapping=(TITLE, COVER), key_field=None)
    assert plan.pictures is not None
    (problem,) = plan.pictures.problems
    assert problem.name == "Crosby; Stills.jpg"
    assert problem.message == "it is not in the zip"


async def test_an_item_without_files_gets_its_cover(world: World) -> None:
    """An item imported before with none is treated as a new one."""
    bare = "title,code,cover,pictures,scans\nAlien,A1,,,\nBrazil,B1,,,\n"
    await world.outcome(await world.upload(bare))
    assert (await world.files())["Alien"] == []
    await world.outcome(await world.upload())
    assert (await world.files())["Alien"][0] == ("Alien.jpg", True, None)


async def test_a_row_left_out_takes_its_pictures_with_it(world: World) -> None:
    """A row with no key is not imported, so there is no item to put them on."""
    table = CSV.replace("Brazil,B1", "Brazil,")
    outcome = await world.outcome(await world.upload(table))
    assert (outcome.items_added, outcome.files_added) == (1, 3)
    assert list(await world.files()) == ["Alien"]


async def test_a_refused_picture_is_reported(world: World) -> None:
    """The usual upload rules apply; here, the size limit."""
    files = {**PICTURES, "brazil.jpg": b"x" * 200}
    outcome = await world.outcome(await world.upload(files=files))
    assert (outcome.items_added, outcome.files_added) == (2, 3)
    assert [r.filename for r in outcome.refused] == ["brazil.jpg"]


async def test_a_picture_that_cannot_be_saved_does_not_lose_the_rest(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The items are in by then, so failing would invite adding them twice."""
    monkeypatch.setattr(
        MediaPackTarget, "attach", AsyncMock(side_effect=OSError("disk full"))
    )
    outcome = await world.outcome(await world.upload())
    assert (outcome.items_added, outcome.files_added) == (2, 0)
    assert {r.reason for r in outcome.refused} == {"It could not be saved."}


async def test_a_damaged_picture_adds_nothing(world: World) -> None:
    """Every picture is read through before the first item is added."""
    data = _zip(CSV, PICTURES).replace(b"alien back", b"alien bacc")
    done = await world.run(await world.upload(data=data))
    assert done.status is ImportStatus.FAILED
    assert done.failure == "'photos/back.txt' in the zip is damaged."
    assert await world.files() == {}


async def test_pictures_that_would_take_too_much_room_stop_it(world: World) -> None:
    """One picture on many rows is stored as many times."""
    world.max_bytes = 20
    item = await world.upload("title,cover\nA,alien.jpg\nB,alien.jpg\n")
    options: dict[str, Any] = {"mapping": (TITLE, COVER), "key_field": None}
    plan = await world.plan(item, **options)
    assert [b.code for b in plan.blockers] == ["ImportTooLargeError"]
    assert (await world.run(item, **options)).status is ImportStatus.FAILED
    assert await world.files() == {}


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        ((ColumnMapping(column="nope", target="$cover"),), "no column 'nope'"),
        (
            (
                ColumnMapping(
                    column="cover",
                    target="$cover",
                    extra=ExtraField(key="art", title="Art", kind=ExtraFieldKind.TEXT),
                ),
            ),
            "not both",
        ),
        (
            (COVER, ColumnMapping(column="scans", target="$cover")),
            "'Cover' is mapped more than once",
        ),
    ],
)
async def test_a_mapping_that_makes_no_sense_is_refused(
    world: World, mapping: tuple[ColumnMapping, ...], message: str
) -> None:
    """As for the other columns."""
    item = await world.upload()
    with pytest.raises(InvalidImportFileError, match=message):
        await world.plan(item, mapping=(TITLE, *mapping), key_field=None)


async def test_one_file_in_two_sets_is_two(world: World) -> None:
    """An attachment is in one set, so the second set gets its own."""
    await world.give_type("box", "front", "rear")
    item = await world.upload("title,front,rear\nA,back.txt;back.txt,back.txt\n")
    mapping = (
        TITLE,
        ColumnMapping(column="front", target="front"),
        ColumnMapping(column="rear", target="rear"),
    )
    await world.outcome(item, item_type="box", key_field=None, mapping=mapping)
    files = await world.files()
    assert files == {"A": [("back.txt", False, "front"), ("back.txt", False, "rear")]}


async def test_a_zip_that_is_gone_says_so(world: World) -> None:
    """Uploads are kept for a day."""
    item = await world.upload()
    world.store.files.clear()
    with pytest.raises(InvalidImportStateError):
        await world.plan(item)


LINKED_CSV = """title,cover,scans
Alien,https://example.com/a/alien.jpg?key=secret,https://example.com/a/back.pdf
Brazil,https://example.com/a/alien.jpg?key=secret,
Dune,https://example.com/gone.jpg,https://example.com/page
"""
LINKED_MAPPING = (TITLE, COVER, ColumnMapping(column="scans", target="scans"))


def _linked(world: World) -> InMemoryWebFiles:
    web = InMemoryWebFiles()
    web.serve(
        "https://example.com/a/alien.jpg?key=secret",
        WebFile(content_type="image/jpeg", filename="alien.jpg", body=b"alien cover"),
    )
    web.serve(
        "https://example.com/a/back.pdf",
        WebFile(content_type="application/pdf", filename="back.pdf", body=b"%PDF-1"),
    )
    web.serve("https://example.com/page", "that address is a web page, not a file")
    world.web = web
    return web


async def test_a_csv_on_its_own_takes_files_at_web_addresses(world: World) -> None:
    """Counted in the preview, fetched once each, and what fails is listed."""
    web = _linked(world)
    item = await world.upload(LINKED_CSV, data=LINKED_CSV.encode(), kind=ImportKind.CSV)
    found = await world.inspect(item)
    assert next(f for f in found.fields if f.key == "scans").importable
    assert found.fetches_links
    options: dict[str, Any] = {"mapping": LINKED_MAPPING, "key_field": None}
    plan = await world.plan(item, **options)
    assert plan.ready
    assert plan.pictures is not None
    assert (plan.pictures.files, plan.pictures.links) == (0, 5)
    assert web.asked == []

    outcome = await world.outcome(item, **options)

    assert (outcome.items_added, outcome.files_added) == (3, 3)
    assert await world.files() == {
        "Alien": [("alien.jpg", True, None), ("back.pdf", False, "scans")],
        "Brazil": [("alien.jpg", True, None)],
        "Dune": [],
    }
    assert web.asked.count("https://example.com/a/alien.jpg?key=secret") == 1
    assert [(r.filename, r.reason) for r in outcome.refused] == [
        (
            "example.com/gone.jpg",
            "Row 4, Cover: that address couldn't be read just now.",
        ),
        (
            "example.com/page",
            "Row 4, Scans: that address is a web page, not a file.",
        ),
    ]
    assert world.progress.calls[0] == ("begin", LINK_IMPORT_PHASES)


async def test_a_cover_at_a_web_address_has_to_be_a_picture(world: World) -> None:
    """Known only once it is fetched, so it is refused then."""
    web = _linked(world)
    table = "title,cover\nAlien,https://example.com/a/back.pdf\n"
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(item, mapping=(TITLE, COVER), key_field=None)

    assert outcome.files_added == 0
    assert [r.reason for r in outcome.refused] == [
        "Row 2, Cover: a cover has to be a picture."
    ]
    assert web.asked == ["https://example.com/a/back.pdf"]


async def test_importing_again_fetches_but_adds_nothing_new(world: World) -> None:
    """The item has the file already, so it is not given a second copy."""
    _linked(world)
    table = "title,cover\nAlien,https://example.com/a/alien.jpg?key=secret\n"
    options: dict[str, Any] = {"mapping": (TITLE, COVER), "key_field": "name"}
    first = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)
    assert (await world.outcome(first, **options)).files_added == 1
    again = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(again, **options)

    assert outcome.files_added == 0
    assert outcome.refused == ()
    assert await world.files() == {"Alien": [("alien.jpg", True, None)]}


async def test_zipped_names_and_web_addresses_mix(world: World) -> None:
    """One cell may name a file in the zip and give an address."""
    _linked(world)
    table = "title,scans\nAlien,photos/back.txt;https://example.com/a/back.pdf\n"
    item = await world.upload(table, PICTURES)

    outcome = await world.outcome(
        item,
        mapping=(TITLE, ColumnMapping(column="scans", target="scans")),
        key_field=None,
        list_separator=";",
    )

    assert outcome.files_added == 2
    assert await world.files() == {
        "Alien": [("back.txt", False, "scans"), ("back.pdf", False, "scans")]
    }


async def test_with_fetching_off_a_web_address_is_not_usable(world: World) -> None:
    """The instance does not connect out, so the address is listed, as before."""
    item = await world.upload(LINKED_CSV, PICTURES)
    plan = await world.plan(item, mapping=LINKED_MAPPING, key_field=None)
    assert plan.pictures is not None
    assert plan.pictures.links == 0
    assert {p.message for p in plan.pictures.problems} == {
        "this is a web address; put the picture in the zip"
    }


async def test_without_a_zip_a_plain_name_says_what_is_missing(world: World) -> None:
    """A name that is not an address has nowhere to be found."""
    _linked(world)
    table = "title,cover\nAlien,alien.jpg\n"
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)
    plan = await world.plan(item, mapping=(TITLE, COVER), key_field=None)
    assert plan.pictures is not None
    assert [p.message for p in plan.pictures.problems] == [
        "it is not a web address, and no files were zipped with the CSV"
    ]


async def test_a_csv_with_no_file_columns_shows_no_fetching(world: World) -> None:
    """Fetching on, but no column names files: no step for them is shown."""
    _linked(world)
    table = "title\nAlien\n"
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(item, mapping=(TITLE,), key_field=None)

    assert outcome.items_added == 1
    assert world.progress.calls[0] == ("begin", IMPORT_PHASES)


async def test_an_address_may_hold_the_list_separator(world: World) -> None:
    """A comma in an address keeps the cell one address; two addresses are two."""
    web = _linked(world)
    url = "https://example.com/a/b,c.jpg"
    web.serve(url, WebFile(content_type="image/jpeg", filename="b,c.jpg", body=b"bc"))
    table = (
        f'title,cover,scans\nAlien,"{url}",'
        + '"https://example.com/a/back.pdf,https://example.com/a/alien.jpg?key=secret"\n'
    )
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    plan = await world.plan(
        item, mapping=LINKED_MAPPING, key_field=None, list_separator=","
    )

    assert plan.pictures is not None
    assert (plan.pictures.links, plan.pictures.problems) == (3, ())


async def test_a_cover_is_one_address(world: World) -> None:
    """Two addresses in a cover cell are refused, as two names are."""
    _linked(world)
    table = (
        "title,cover\nAlien,https://example.com/a/back.pdf;"
        + "https://example.com/gone.jpg\n"
    )
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    plan = await world.plan(
        item, mapping=(TITLE, COVER), key_field=None, list_separator=";"
    )

    assert plan.pictures is not None
    assert [p.message for p in plan.pictures.problems] == ["a cover is one picture"]


async def test_a_fetch_that_breaks_loses_only_its_file(world: World) -> None:
    """The rest are still fetched and the row is still added."""
    web = _linked(world)
    broken = AsyncMock(
        side_effect=[
            RuntimeError("boom"),
            await web.fetch("https://example.com/a/back.pdf"),
        ]
    )
    web.fetch = broken  # type: ignore[method-assign]
    table = (
        "title,scans\nAlien,https://example.com/gone.jpg\n"
        + "Brazil,https://example.com/a/back.pdf\n"
    )
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(
        item,
        mapping=(TITLE, ColumnMapping(column="scans", target="scans")),
        key_field=None,
    )

    assert (outcome.items_added, outcome.files_added) == (2, 1)
    assert [r.reason for r in outcome.refused] == [
        "Row 2, Scans: it could not be saved."
    ]


async def test_large_fetched_files_are_fetched_again_not_held(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past what may be held, an address named twice is asked twice."""
    monkeypatch.setattr(picture_attacher, "_KEEP_FETCHED", 5)
    web = _linked(world)
    table = (
        "title,cover\nAlien,https://example.com/a/alien.jpg?key=secret\n"
        + "Brazil,https://example.com/a/alien.jpg?key=secret\n"
    )
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(item, mapping=(TITLE, COVER), key_field=None)

    assert outcome.files_added == 2
    assert web.asked.count("https://example.com/a/alien.jpg?key=secret") == 2


async def test_a_fetched_photo_stored_without_its_position_is_known(
    world: World,
) -> None:
    """Imported again, the same photo is not added twice once its position is out."""
    world.max_file = 10_000
    world.removes_location = True
    web = _linked(world)
    photo = _photo()
    url = "https://example.com/photo.jpg"
    web.serve(url, WebFile(content_type="image/jpeg", filename="photo.jpg", body=photo))
    table = f"title,cover\nAlien,{url}\n"
    options: dict[str, Any] = {"mapping": (TITLE, COVER), "key_field": "name"}
    first = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)
    assert (await world.outcome(first, **options)).files_added == 1
    again = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(again, **options)

    assert outcome.files_added == 0


async def test_an_address_in_the_cover_and_a_set_is_one_file(world: World) -> None:
    """As a zipped file named twice is: the cover, and in the set."""
    web = _linked(world)
    url = "https://example.com/a/alien.jpg?key=secret"
    table = f"title,cover,scans\nAlien,{url},{url}\n"
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(item, mapping=LINKED_MAPPING, key_field=None)

    assert outcome.files_added == 1
    assert await world.files() == {"Alien": [("alien.jpg", True, "scans")]}
    assert web.asked == [url]


async def test_addresses_are_not_fetched_when_files_cannot_be_read(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The item may hold the file already, so nothing is fetched or added."""
    web = _linked(world)
    monkeypatch.setattr(
        MediaPackSource, "list_files", AsyncMock(side_effect=PermissionError)
    )
    table = "title,cover\nAlien,https://example.com/a/alien.jpg?key=secret\n"
    item = await world.upload(table, data=table.encode(), kind=ImportKind.CSV)

    outcome = await world.outcome(item, mapping=(TITLE, COVER), key_field=None)

    assert (outcome.items_added, outcome.files_added) == (1, 0)
    assert [r.reason for r in outcome.refused] == [
        "Row 2, Cover: it could not be saved."
    ]
    assert web.asked == []
