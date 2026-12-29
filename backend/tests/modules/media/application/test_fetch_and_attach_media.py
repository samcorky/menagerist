"""Keeping a copy of the file an item's link field points to."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.persistence.in_memory_item_links import (
    InMemoryItemLinks,
)
from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.in_memory_media_attachment_repository import (  # noqa: E501
    InMemoryMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.sniffing.filetype_sniffer import FiletypeSniffer
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.application.fetch_and_attach_media import (
    FetchAndAttachMedia,
    FetchAndAttachMediaCommand,
)
from app.modules.media.application.upload_and_attach_media import UploadAndAttachMedia
from app.modules.media.domain.errors import (
    LinkNotFoundError,
    LinkUnreachableError,
    MediaFileTooLargeError,
    NotAFileError,
)
from app.modules.media.ports.item_links import ItemLink
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)

if TYPE_CHECKING:
    from app.modules.media.domain.media_attachment import (
        AttachmentTarget,
        MediaAttachment,
    )

ALICE = Actor(id=uuid.UUID(int=101), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=102), roles=frozenset({"member"}))
ITEM = uuid.UUID(int=7)
URL = "https://www.st.com/resource/en/datasheet/lm317.pdf?ts=1"
PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\n"


class _Targets:
    async def can_attach(
        self, target_type: AttachmentTarget, target_id: uuid.UUID, scope: ContentFilter
    ) -> bool:
        return True


class _Policy:
    async def check(self, target: AttachmentTarget, asset: object) -> None:
        return None


class _World:
    def __init__(self, name: str = "LM317T Datasheet") -> None:
        self.assets = InMemoryMediaAssetRepository()
        attachments = InMemoryMediaAttachmentRepository(self.assets)
        self.storage = InMemoryMediaStorage()
        uow = create_in_memory_media_uow(
            make_in_memory_repos(assets=self.assets, attachments=attachments)
        )
        guard = InMemoryAccessGuard()
        upload = UploadAndAttachMedia(
            uow,
            guard,
            self.storage,
            _Policy(),
            InMemoryImageProcessor(),
            _Targets(),
        )
        self.links = InMemoryItemLinks()
        self.links.add(ALICE.id, ITEM, "datasheet", ItemLink(url=URL, name=name))
        self.http = InMemoryOutboundHttp()
        self.use_case = FetchAndAttachMedia(
            guard, self.links, self.http, FiletypeSniffer(), upload
        )

    def serve(self, body: bytes, content_type: str = "application/pdf") -> None:
        self.http.reply(
            URL,
            OutboundResponse(
                url=URL, status=200, headers={"content-type": content_type}, body=body
            ),
        )

    async def keep(
        self, actor: Actor = ALICE, field: str = "datasheet"
    ) -> MediaAttachment:
        return await self.use_case.handle(
            FetchAndAttachMediaCommand(target_id=ITEM, field=field, max_size=1000),
            actor,
        )


async def test_the_file_a_link_holds_is_kept_by_what_its_bytes_say() -> None:
    """Its type comes from its first bytes, never the type the server claims."""
    world = _World()
    world.serve(PDF, content_type="text/plain")

    attachment = await world.keep()

    asset = await world.assets.get(attachment.asset_id, scope=ContentFilter.everyone())
    assert asset is not None
    assert (asset.filename, asset.content_type) == (
        "LM317T Datasheet.pdf",
        "application/pdf",
    )
    assert attachment.target_id == ITEM
    assert world.http.requests[0].url == URL
    assert world.http.requests[0].max_bytes == 1000


async def test_a_web_page_is_no_file() -> None:
    """A page has no magic bytes of a file, and nothing is kept of it."""
    world = _World()
    world.serve(b"<!doctype html><html><body>Datasheet</body></html>", "text/html")

    with pytest.raises(NotAFileError):
        await world.keep()
    assert world.storage._files == {}


async def test_a_link_that_is_not_there_or_not_theirs_is_not_fetched() -> None:
    """Another person's item, and a field with no address, are not found."""
    world = _World()
    world.serve(PDF)

    for actor, field in ((BOB, "datasheet"), (ALICE, "manual")):
        with pytest.raises(LinkNotFoundError):
            await world.keep(actor, field)
    assert world.http.requests == []


async def test_an_address_that_cannot_be_read_says_so_and_what_was_done() -> None:
    """The note is for operators: it names the operation, never the address."""
    world = _World()
    world.http.reply(URL, OutboundHttpError(OutboundFailure.NETWORK))

    with pytest.raises(LinkUnreachableError) as raised:
        await world.keep()
    assert raised.value.__notes__ == ["fetch a link"]


async def test_a_file_larger_than_uploads_may_be_is_refused() -> None:
    """The upload limit holds for a fetched file too."""
    world = _World()
    world.serve(PDF + b"x" * 2000)

    with pytest.raises(MediaFileTooLargeError):
        await world.keep()
    assert world.storage._files == {}


async def test_a_name_is_made_safe_for_a_file() -> None:
    """Marks a file system or a download header could trip on are taken out."""
    world = _World(name='A/B: "part" <1>')
    world.serve(PDF)

    attachment = await world.keep()

    asset = await world.assets.get(attachment.asset_id, scope=ContentFilter.everyone())
    assert asset is not None
    assert asset.filename == "A B part 1.pdf"
