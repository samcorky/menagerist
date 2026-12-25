"""An exported file with its pictures: checked whole, then added, then attached."""

import hashlib
import io
import json
import uuid
import zipfile
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.entrypoints.api.shared.bridges.example_targets import in_memory_cover_stores
from app.entrypoints.api.shared.bridges.transfer_media import MediaPackTarget
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.transfer.adapters.codecs.menagerist_bundle import MenageristBundleCodec
from app.modules.transfer.adapters.storage.bundle_archives import InMemoryBundleArchives
from app.modules.transfer.adapters.storage.in_memory_import_files import (
    InMemoryImportFileStore,
)
from app.modules.transfer.application.bundle_archives import (
    BundleTargets,
    ImportStoredBundle,
    ImportStoredBundleCommand,
    PlanStoredBundle,
    PlanStoredBundleQuery,
)
from app.modules.transfer.application.codecs import CodecRegistry
from app.modules.transfer.domain.errors import (
    BundleConflictError,
    InvalidBundleError,
    InvalidImportStateError,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest
from app.shared_kernel.progress import RecordingProgress

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.modules.media.domain.media_asset import MediaAsset
    from app.modules.media.domain.media_attachment import MediaAttachment
    from app.modules.transfer.application import bundle_archives
    from app.modules.transfer.domain.item_import import ImportOutcome
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
FILE_ID = uuid.UUID(int=0xF1)
MAX_FILE = 5000
NOTE = b"Bought in 1979."
SLEEVE = b"The back of the sleeve."


def _photo() -> bytes:
    """A small picture that says where it was taken."""
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (51.0, 30.0, 26.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 10, 20)).save(buffer, "JPEG", exif=exif.tobytes())
    return buffer.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bundle(**extra: object) -> dict[str, Any]:
    return {
        "format": "menagerist-bundle",
        "version": 3,
        "presets": [],
        "relationship_types": [
            {"ref": "by", "slug": "made-by", "label": "Made by", "directional": True}
        ],
        "items": [{"ref": "disc", "name": "Disc"}, {"ref": "band", "name": "Band"}],
        "connections": [{"source_ref": "disc", "target_ref": "band", "type_ref": "by"}],
        **extra,
    }


def _manifest(
    files: list[bytes], attachments: list[dict[str, Any]], content_type: str
) -> dict[str, Any]:
    return {
        "format": "menagerist-bundle-files",
        "version": 1,
        "files": [
            {"sha256": _sha(data), "size": len(data), "content_type": content_type}
            for data in files
        ],
        "attachments": attachments,
    }


def _zip(members: dict[str, bytes], method: int = zipfile.ZIP_STORED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _archive(
    files: list[bytes],
    attachments: list[dict[str, Any]],
    *,
    bundle: dict[str, Any] | None = None,
    method: int = zipfile.ZIP_STORED,
    content_type: str = "text/plain",
) -> bytes:
    manifest = _manifest(files, attachments, content_type)
    return _zip(
        {
            "bundle.json": json.dumps(bundle or _bundle()).encode(),
            "manifest.json": json.dumps(manifest).encode(),
            **{f"media/{_sha(data)}": data for data in files},
        },
        method,
    )


class World:
    """One person's collection and one uploaded file."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.store = InMemoryImportFileStore()
        self.progress = RecordingProgress()
        self.guard = InMemoryAccessGuard()
        targets = shared.targets(ALICE)
        self.targets = BundleTargets(
            presets=targets.presets,
            graph=targets.graph,
            collections=targets.collections,
        )
        self.archives = InMemoryBundleArchives(self.store, max_bytes=100_000)
        self.codecs = CodecRegistry([MenageristBundleCodec()])

        self.removes_location = False
        self.max_file = MAX_FILE

    async def _removes_location(self) -> bool:
        return self.removes_location

    def put(self, data: bytes) -> None:
        """Make `data` the uploaded file."""
        self.store.files[ALICE.id, FILE_ID] = data

    async def plan(self) -> bundle_archives.StoredBundlePlan:
        """Preview the uploaded file."""
        return await PlanStoredBundle(
            self.guard, self.archives, self.codecs, self.targets, "0.2026.12.0"
        ).handle(PlanStoredBundleQuery(import_id=FILE_ID), ALICE)

    async def run(self) -> ImportOutcome:
        """Import the uploaded file."""
        media = MediaPackTarget(
            in_memory_cover_stores(self.shared.media_repos, self.shared.graph_repos),
            ALICE,
            storage=InMemoryMediaStorage(),
            max_size=self.max_file,
            removes_location=self._removes_location,
            access=self.guard,
        )
        return await ImportStoredBundle(
            self.guard, self.archives, self.codecs, self.targets, media, self.progress
        ).handle(ImportStoredBundleCommand(import_id=FILE_ID), ALICE)

    async def nodes(self) -> list[Node]:
        """Everything the person has now, oldest first."""
        return await self.shared.graph_repos.nodes.list(
            scope=ContentFilter.of(ALICE.id), after=None, limit=50
        )

    async def items(self) -> dict[str, Node]:
        """What the person has now, by name."""
        return {node.name: node for node in await self.nodes()}

    async def files(
        self, target: AttachmentTarget, target_id: uuid.UUID
    ) -> list[tuple[MediaAttachment, MediaAsset]]:
        """The files on an item or a connection, in order."""
        repos, scope = self.shared.media_repos, ContentFilter.of(ALICE.id)
        found = []
        for a in await repos.attachments.list_for_target(
            target, target_id, scope=scope
        ):
            asset = await repos.assets.get(a.asset_id, scope=scope)
            assert asset is not None
            found.append((a, asset))
        return found


@pytest.fixture
def world(shared: Shared) -> World:
    """A person with nothing yet."""
    return World(shared)


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
async def test_items_arrive_with_their_files(world: World, method: int) -> None:
    """Names, sets, covers, credit and order come too, on items and connections."""
    attachments: list[dict[str, Any]] = [
        {
            "sha256": _sha(SLEEVE),
            "filename": "sleeve.txt",
            "item": "disc",
            "cover": True,
        },
        {
            "sha256": _sha(NOTE),
            "filename": "note.txt",
            "item": "disc",
            "set": "papers",
            "source_provider": "discogs",
            "source_ref": "42",
        },
        {"sha256": _sha(NOTE), "filename": "same.txt", "item": "band"},
        {"sha256": _sha(NOTE), "filename": "receipt.txt", "connection": 0},
    ]
    world.put(_archive([SLEEVE, NOTE], attachments, method=method))

    plan = await world.plan()
    assert plan.plan.ready
    # What attaching them takes up: the note is on three things, so three copies.
    assert (plan.files, plan.files_size) == (4, len(SLEEVE) + 3 * len(NOTE))
    assert await world.items() == {}

    outcome = await world.run()

    assert (outcome.items_added, outcome.connections_added) == (2, 1)
    assert (outcome.files_added, outcome.files_refused) == (4, 0)
    items = await world.items()
    disc = await world.files(AttachmentTarget.NODE, items["Disc"].id)
    assert [asset.filename for _, asset in disc] == ["sleeve.txt", "note.txt"]
    assert disc[0][0].attribute_key is AttachmentKey.COVER
    assert disc[1][0].field_key == "papers"
    assert (disc[1][1].source_provider, disc[1][1].source_ref) == ("discogs", "42")
    [(_, same)] = await world.files(AttachmentTarget.NODE, items["Band"].id)
    # Its own copy, so deleting one item's file leaves the other's.
    assert same.sha256 == _sha(NOTE)
    assert same.id != disc[1][1].id
    edges = await world.shared.graph_repos.edges.list(
        scope=ContentFilter.of(ALICE.id), page=PageRequest(limit=5)
    )
    [edge] = edges.items
    [(_, receipt)] = await world.files(AttachmentTarget.EDGE, edge.id)
    assert receipt.filename == "receipt.txt"


async def test_a_plain_file_imports_without_files(world: World) -> None:
    """The JSON file is still valid on its own."""
    world.put(json.dumps(_bundle()).encode())
    assert (await world.plan()).files == 0
    outcome = await world.run()
    assert (outcome.items_added, outcome.files_added) == (2, 0)


async def test_a_file_from_somewhere_else_says_so(world: World) -> None:
    """In words, not as a format the person has never heard of."""
    world.put(b'{"hello": "there"}')
    with pytest.raises(InvalidBundleError, match="isn't a file Menagerist exported"):
        await world.plan()


async def test_a_file_that_is_not_allowed_is_named_and_its_item_kept(
    world: World,
) -> None:
    """Too large for an upload here is too large in a zip, and costs only itself."""
    large = b"x" * (MAX_FILE + 1)
    world.put(
        _archive(
            [large, NOTE],
            [
                {"sha256": _sha(large), "filename": "scan.txt", "item": "disc"},
                {"sha256": _sha(NOTE), "filename": "note.txt", "item": "disc"},
            ],
        )
    )
    outcome = await world.run()
    assert (outcome.items_added, outcome.files_added) == (2, 1)
    assert outcome.files_refused == 1
    [refused] = outcome.refused
    assert refused.filename == "scan.txt"
    assert refused.reason


async def test_a_photo_loses_its_position_if_the_person_asked_for_that(
    world: World,
) -> None:
    """The setting for photos a person adds holds for the ones a zip brings."""
    photo = _photo()
    on_disc = [{"sha256": _sha(photo), "filename": "a.jpg", "item": "disc"}]
    data = _archive([photo], on_disc, content_type="image/jpeg")
    world.max_file = len(photo)
    for removes in (False, True):
        world.put(data)
        world.removes_location = removes
        await world.run()
    assets = [
        asset
        for node in await world.nodes()
        for _, asset in await world.files(AttachmentTarget.NODE, node.id)
    ]
    assert [asset.position is None for asset in assets] == [False, True]


async def test_a_file_that_cannot_be_saved_does_not_fail_the_import(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The items are in by then, and running it again would add them all twice."""
    monkeypatch.setattr(
        MediaPackTarget, "attach", AsyncMock(side_effect=OSError("disk full"))
    )
    world.put(
        _archive(
            [NOTE], [{"sha256": _sha(NOTE), "filename": "note.txt", "item": "disc"}]
        )
    )
    outcome = await world.run()
    assert (outcome.items_added, outcome.files_added) == (2, 0)
    assert outcome.refused[0].reason == "It could not be saved."


async def test_a_connection_that_was_not_made_leaves_its_file_out(
    world: World,
) -> None:
    """A repeated connection is skipped by the plan, so its file has nowhere to go."""
    link = {"source_ref": "disc", "target_ref": "band", "type_ref": "by"}
    world.put(
        _archive(
            [NOTE],
            [{"sha256": _sha(NOTE), "filename": "note.txt", "connection": 1}],
            bundle=_bundle(connections=[link, link]),
        )
    )
    outcome = await world.run()
    assert outcome.files_added == 0
    assert outcome.refused[0].reason == "What it belongs to was not added."


async def test_a_damaged_file_stops_everything_before_it_starts(world: World) -> None:
    """The bytes are checked against their checksum before an item is added."""
    data = _archive(
        [NOTE], [{"sha256": _sha(NOTE), "filename": "note.txt", "item": "disc"}]
    )
    # Same length, other bytes, with the zip's own checksum made to match.
    broken = _zip(
        {
            info.filename: (
                b"Stolen in 1979."
                if info.filename.startswith("media/")
                else zipfile.ZipFile(io.BytesIO(data)).read(info)
            )
            for info in zipfile.ZipFile(io.BytesIO(data)).infolist()
        }
    )
    world.put(broken)
    assert (await world.plan()).plan.ready
    with pytest.raises(InvalidBundleError, match="damaged"):
        await world.run()
    assert await world.items() == {}


async def test_a_file_that_has_gone_says_so(world: World) -> None:
    """The upload expired between the preview and the import."""
    with pytest.raises(InvalidImportStateError, match="no longer stored"):
        await world.plan()
    with pytest.raises(InvalidImportStateError, match="no longer stored"):
        await world.run()


async def test_a_blocked_file_adds_nothing(world: World) -> None:
    """The person's type of that name lacks a field the item uses."""

    def bundle(properties: dict[str, Any], items: list[dict[str, Any]]) -> bytes:
        schema = {"type": "object", "properties": properties}
        disc = {
            "ref": "t",
            "slug": "disc",
            "label": "Disc",
            "attributes_schema": schema,
        }
        return json.dumps(
            _bundle(item_types=[disc], items=items, connections=[])
        ).encode()

    world.put(bundle({}, []))
    await world.run()
    code = {"type": "string", "title": "Code", "x-menagerist": {"kind": "text"}}
    item = {"ref": "a", "name": "A", "type_ref": "t", "attributes": {"code": "x"}}
    world.put(bundle({"code": code}, [item]))

    assert not (await world.plan()).plan.ready
    with pytest.raises(BundleConflictError):
        await world.run()
    assert await world.items() == {}
