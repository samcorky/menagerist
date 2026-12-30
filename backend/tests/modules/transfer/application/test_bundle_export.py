"""An export with its files: what comes out goes back in, whole."""

import hashlib
import io
import json
import uuid
import zipfile
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from app.entrypoints.api.shared.bridges.example_targets import in_memory_cover_stores
from app.entrypoints.api.shared.bridges.transfer_media import (
    MediaPackSource,
    MediaPackTarget,
)
from app.modules.media.adapters.imaging.location_metadata import read_location
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.adapters.storage.bundle_archives import InMemoryBundleArchives
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.adapters.storage.zip_archive_writer import ZipArchiveWriter
from app.modules.transfer.application import bundle_export
from app.modules.transfer.application.bundle_archives import (
    BundleTargets,
    ImportStoredBundle,
    ImportStoredBundleCommand,
)
from app.modules.transfer.application.bundle_export import (
    ArchivePlan,
    ExportBundleArchive,
    ExportBundleArchiveQuery,
    ExportContents,
    PlanBundleArchive,
)
from app.modules.transfer.application.bundle_files import ExportBundleQuery
from app.modules.transfer.application.codecs import CodecRegistry
from app.modules.transfer.domain.bundle import (
    BundleConnection,
    BundleItem,
    BundleRelationshipType,
)
from app.modules.transfer.domain.bundle_archive import ArchivedAttachment
from app.modules.transfer.domain.errors import InvalidBundleError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from app.modules.transfer.domain.item_import import ImportOutcome
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
FILE_ID = uuid.UUID(int=0xF1)
GUARD = InMemoryAccessGuard()
CODECS = CodecRegistry([MenageristBundleCodec()])
NOTE = b"Bought in 1979."
LIMIT = 1_000_000


def _photo() -> bytes:
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (51.0, 30.0, 26.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 10, 20)).save(buffer, "JPEG", exif=exif.tobytes())
    return buffer.getvalue()


async def _keeps_location() -> bool:
    return False


async def _chunks(data: bytes) -> AsyncGenerator[bytes]:
    yield data


class Home:
    """Where people keep their items and files."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.storage = InMemoryMediaStorage()
        self.stores = in_memory_cover_stores(shared.media_repos, shared.graph_repos)
        self.max_bytes = LIMIT

    def _media(self, actor: Actor) -> MediaPackTarget:
        return MediaPackTarget(
            self.stores,
            actor,
            storage=self.storage,
            max_size=LIMIT,
            removes_location=_keeps_location,
            access=GUARD,
        )

    async def item(self, name: str, actor: Actor = ALICE) -> uuid.UUID:
        """Add an item."""
        graph = self.shared.targets(actor).graph
        made = await graph.create_item(BundleItem(ref="x", name=name), type_slug=None)
        return made.entity_id

    async def join(self, source: uuid.UUID, target: uuid.UUID) -> uuid.UUID:
        """Connect two items."""
        graph = self.shared.targets(ALICE).graph
        await graph.create_relationship_type(
            BundleRelationshipType(ref="by", slug="made-by", label="Made by"), {}
        )
        made = await graph.create_connection(
            BundleConnection(source_ref="a", target_ref="b", type_ref="by"),
            source_id=source,
            target_id=target,
            type_slug="made-by",
        )
        return made.entity_id

    async def attach(
        self,
        entity_id: uuid.UUID,
        data: bytes,
        filename: str,
        *,
        actor: Actor = ALICE,
        connection: bool = False,
        content_type: str | None = None,
        **extra: Any,  # noqa: ANN401
    ) -> None:
        """Put a file on an item or a connection, as uploading it does."""
        content_type = content_type or (
            "image/jpeg" if filename.endswith(".jpg") else "text/plain"
        )
        file = ArchivedAttachment(
            sha256="",
            filename=filename,
            connection=0 if connection else None,
            **extra,
        )
        problem = await self._media(actor).attach(
            file, content_type=content_type, entity_id=entity_id, chunks=_chunks(data)
        )
        assert problem is None

    def _parts(self, actor: Actor) -> tuple[Any, ...]:
        targets = self.shared.targets(actor)
        return (
            GUARD,
            CODECS,
            targets.presets,
            targets.graph,
            targets.collections,
            "0.2026.12.0",
        )

    def _source(self, actor: Actor) -> MediaPackSource:
        return MediaPackSource(self.stores, actor, storage=self.storage, access=GUARD)

    async def plan(self, *ids: uuid.UUID) -> ArchivePlan:
        """Count what an export would take."""
        return await PlanBundleArchive(
            *self._parts(ALICE), media=self._source(ALICE), max_bytes=self.max_bytes
        ).handle(ExportBundleQuery(item_ids=list(ids)), ALICE)

    async def export(
        self, *ids: uuid.UUID, remove_location: bool = True, actor: Actor = ALICE
    ) -> bytes:
        """Export the items as a zip."""
        chunks = await ExportBundleArchive(
            *self._parts(actor),
            media=self._source(actor),
            max_bytes=self.max_bytes,
            writer=ZipArchiveWriter(),
        ).handle(
            ExportBundleArchiveQuery(
                export=ExportBundleQuery(item_ids=list(ids)),
                remove_location=remove_location,
            ),
            actor,
        )
        return b"".join([chunk async for chunk in chunks])

    async def give(self, data: bytes, actor: Actor) -> ImportOutcome:
        """Import a zip as someone else."""
        store = InMemoryImportFileStore()
        store.files[actor.id, FILE_ID] = data
        targets = self.shared.targets(actor)
        return await ImportStoredBundle(
            GUARD,
            InMemoryBundleArchives(store, max_bytes=self.max_bytes),
            CODECS,
            BundleTargets(
                presets=targets.presets,
                graph=targets.graph,
                collections=targets.collections,
            ),
            self._media(actor),
        ).handle(ImportStoredBundleCommand(import_id=FILE_ID), actor)


@pytest.fixture
def home(shared: Shared) -> Home:
    """An instance with nobody's items yet."""
    return Home(shared)


def _open(data: bytes) -> tuple[zipfile.ZipFile, dict[str, Any]]:
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert archive.testzip() is None
    return archive, json.loads(archive.read("manifest.json"))


async def test_what_is_exported_can_be_given_to_someone_else(home: Home) -> None:
    """Covers, sets, names, credit and files on connections all survive the trip."""
    disc, band = await home.item("Disc"), await home.item("Band")
    edge = await home.join(disc, band)
    photo = _photo()
    await home.attach(disc, photo, "sleeve.jpg", cover=True)
    await home.attach(
        disc, NOTE, "note.txt", field_key="papers", source_provider="p", source_ref="7"
    )
    await home.attach(band, NOTE, "same.txt")
    await home.attach(edge, NOTE, "receipt.txt", connection=True)

    plan = await home.plan(disc, band)
    assert plan == ArchivePlan(
        contents=ExportContents(items=2, connections=1, connection_types=1),
        files=4,
        files_size=len(photo) + 3 * len(NOTE),
    )
    data = await home.export(disc, band)
    archive, _ = _open(data)
    # The note is on three things and in the zip once.
    assert len([n for n in archive.namelist() if n.startswith("media/")]) == 2

    outcome = await home.give(data, BOB)

    assert (outcome.items_added, outcome.connections_added) == (2, 1)
    assert (outcome.files_added, outcome.files_refused) == (4, 0)
    scope = ContentFilter.of(BOB.id)
    repos = home.shared.graph_repos
    items = {
        n.name: n for n in await repos.nodes.list(scope=scope, after=None, limit=9)
    }
    edges = (await repos.edges.list(scope=scope, page=PageRequest(limit=9))).items
    media = home.shared.media_repos.attachments
    on_disc = await media.list_files(
        AttachmentTarget.NODE, [items["Disc"].id], scope=scope
    )
    assert [(a.attribute_key, a.field_key, f.filename) for a, f in on_disc] == [
        (AttachmentKey.COVER, None, "sleeve.jpg"),
        (None, "papers", "note.txt"),
    ]
    assert (on_disc[1][1].source_provider, on_disc[1][1].source_ref) == ("p", "7")
    [(_, receipt)] = await media.list_files(
        AttachmentTarget.EDGE, [edges[0].id], scope=scope
    )
    assert receipt.filename == "receipt.txt"


async def test_photos_lose_their_place_unless_asked_to_keep_it(home: Home) -> None:
    """Only the copy in the zip changes, and the zip still agrees with itself."""
    disc = await home.item("Disc")
    photo = _photo()
    await home.attach(disc, photo, "a.jpg")
    for remove in (True, False):
        archive, manifest = _open(await home.export(disc, remove_location=remove))
        written = archive.read(f"media/{manifest['files'][0]['sha256']}")
        assert (read_location(written) is None) is remove
    [(_, stored)] = await home.shared.media_repos.attachments.list_files(
        AttachmentTarget.NODE, [disc], scope=ContentFilter.of(ALICE.id)
    )
    kept = home.storage.retrieve(stored.id, MediaStatus.ATTACHED)
    assert b"".join([chunk async for chunk in kept]) == photo
    assert (await home.give(await home.export(disc), BOB)).files_added == 1


async def test_a_photo_kept_under_the_wrong_type_loses_its_place_too(
    home: Home,
) -> None:
    """A JPEG sent as a PNG is stored as plain data, but its bytes say what it is."""
    disc = await home.item("Disc")
    await home.attach(disc, _photo(), "lamp.png", content_type="image/png")
    archive, manifest = _open(await home.export(disc))
    [file] = manifest["files"]
    assert file["content_type"] == "application/octet-stream"
    assert read_location(archive.read(f"media/{file['sha256']}")) is None


async def test_a_file_changed_during_the_export_does_not_spoil_the_zip(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is read once, so its checksum is always that of the bytes sent."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "note.txt")
    contents = iter([NOTE, NOTE[::-1]])
    monkeypatch.setattr(
        home.storage, "retrieve", lambda *_args: _chunks(next(contents))
    )
    data = await home.export(disc)
    assert _open(data)[0].read(f"media/{hashlib.sha256(NOTE).hexdigest()}") == NOTE


async def test_one_file_on_two_items_is_read_once_and_listed_twice(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same stored file, not two uploads that happen to be alike."""
    disc, band = await home.item("Disc"), await home.item("Band")
    await home.attach(disc, NOTE, "note.txt")
    attachments = home.shared.media_repos.attachments
    [(_, asset)] = await attachments.list_files(
        AttachmentTarget.NODE, [disc], scope=ContentFilter.of(ALICE.id)
    )
    await attachments.add(MediaAttachment.for_node(asset_id=asset.id, node_id=band))
    # A second read would find nothing left to give.
    contents = iter([NOTE])
    monkeypatch.setattr(
        home.storage, "retrieve", lambda *_args: _chunks(next(contents))
    )
    _, manifest = _open(await home.export(disc, band))
    assert len(manifest["files"]) == 1
    assert [a["item"] for a in manifest["attachments"]] == [str(disc), str(band)]


async def test_a_long_name_keeps_its_ending(home: Home) -> None:
    """Without it nobody's computer would know how to open the file."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "a" * 300 + ".txt")
    [attachment] = _open(await home.export(disc))[1]["attachments"]
    assert len(attachment["filename"]) == 255
    assert attachment["filename"].endswith("a.txt")


async def test_a_file_whose_bytes_are_missing_is_left_out(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rest of the zip is whole, so it can still be imported."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "gone.txt")

    async def gone(*_args: object) -> AsyncGenerator[bytes]:
        raise FileNotFoundError
        yield b""

    monkeypatch.setattr(home.storage, "retrieve", gone)
    data = await home.export(disc)
    assert _open(data)[1]["attachments"] == []
    assert (await home.give(data, BOB)).items_added == 1


async def test_nobody_exports_another_persons_items_or_files(home: Home) -> None:
    """An id that is not theirs is not found, before anything is sent."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "note.txt")
    with pytest.raises(NotFoundError):
        await home.export(disc, actor=BOB)


async def test_too_much_for_one_zip_is_refused_with_the_reason(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The preview says so, and the export refuses before its first byte."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "note.txt")
    assert (await home.plan(disc)).problem is None

    home.max_bytes = 100
    plan = await home.plan(disc)
    assert plan.files == 1
    assert plan.problem is not None
    assert "more than the" in plan.problem
    with pytest.raises(InvalidBundleError, match="more than the"):
        await home.export(disc)

    home.max_bytes = LIMIT
    monkeypatch.setattr(bundle_export, "MAX_ARCHIVE_FILES", 0)
    assert "pictures and files" in str((await home.plan(disc)).problem)
    monkeypatch.setattr(bundle_export, "MAX_BUNDLE_BYTES", 1)
    assert "too many items" in str((await home.plan(disc)).problem)


@pytest.mark.parametrize("limit", ["MAX_FILE_ITEMS", "MAX_MANIFEST_BYTES"])
async def test_what_the_import_would_refuse_is_not_exported(
    home: Home, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    """A zip that cannot come back is worse than none."""
    disc = await home.item("Disc")
    await home.attach(disc, NOTE, "note.txt")
    monkeypatch.setattr(bundle_export, limit, 0)
    assert (await home.plan(disc)).problem is not None


async def test_the_plan_says_when_places_are_rounded(home: Home) -> None:
    """A field set to show less than the exact place is told of before saving."""
    place = {"lat": 51.50722, "lon": -0.1275, "name": "Home"}

    def schema(precision: str) -> dict[str, Any]:
        meta = {"kind": "location", "precision": precision}
        field = {"type": "object", "title": "Place", "x-menagerist": meta}
        return {"type": "object", "properties": {"place": field}}

    graph = home.shared.targets(ALICE).graph
    for precision, rounds in (("exact", False), ("1km", True)):
        made = await graph.create_item(
            BundleItem(
                ref="x",
                name="Lamp",
                attributes={"place": place},
                extra_schema=schema(precision),
            ),
            type_slug=None,
        )
        assert (await home.plan(made.entity_id)).rounds_places is rounds


async def test_the_plan_says_what_comes_with_a_type(home: Home) -> None:
    """A connection type on its own is counted, with nothing else to come."""
    disc, band = await home.item("Disc"), await home.item("Band")
    await home.join(disc, band)
    page = await home.shared.graph_repos.edge_types.list(
        scope=ContentFilter.of(ALICE.id), page=PageRequest(limit=9)
    )
    [made_by] = page.items
    plan = await PlanBundleArchive(
        *home._parts(ALICE), media=home._source(ALICE), max_bytes=home.max_bytes
    ).handle(ExportBundleQuery(relationship_type_ids=[made_by.id]), ALICE)
    assert plan.contents == ExportContents(connection_types=1)
    assert plan.files == 0
