"""Enrichment's view of an item's pictures: what it holds, and taking some away."""

import uuid

from app.entrypoints.api.shared.bridges.enrichment_item_pictures import (
    MediaItemPictures,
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
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.application.delete_media import DeleteMedia
from app.modules.media.application.list_node_media import ListNodeMedia
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import AttachmentKey, MediaAttachment
from app.platform.config.media import MediaSettings
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR


class _World:
    """An item's files, in memory, behind the bridge."""

    def __init__(self) -> None:
        self.assets = InMemoryMediaAssetRepository()
        self.attachments = InMemoryMediaAttachmentRepository(self.assets)
        repos = make_in_memory_repos(assets=self.assets, attachments=self.attachments)
        guard = InMemoryAccessGuard()
        self.storage = InMemoryMediaStorage()
        self.item = uuid.uuid4()
        self.bridge = MediaItemPictures(
            upload=None,  # type: ignore[arg-type]
            cover=None,  # type: ignore[arg-type]
            settings=MediaSettings(),
            listing=ListNodeMedia(repos, guard),
            deleting=DeleteMedia(
                create_in_memory_media_uow(
                    make_in_memory_repos(
                        assets=self.assets, attachments=self.attachments
                    )
                ),
                guard,
                self.storage,
            ),
        )

    async def attach(
        self,
        *,
        provider: str | None = None,
        ref: str | None = None,
        cover: bool = False,
    ) -> MediaAsset:
        asset = MediaAsset.create(
            owner_id=SYSTEM_ACTOR.id,
            filename="f.jpg",
            content_type="image/jpeg",
            size=1,
            sha256="x",
            source_provider=provider,
            source_ref=ref,
        )
        await self.assets.add(asset)
        await self.attachments.add(
            MediaAttachment.for_node(
                asset_id=asset.id,
                node_id=self.item,
                attribute_key=AttachmentKey.COVER if cover else None,
            )
        )
        return asset


async def test_an_item_holds_the_source_pictures_it_was_given() -> None:
    """Only files that came from a source count, each by its source and picture."""
    world = _World()
    await world.attach(provider="open_library", ref="cover-1")
    await world.attach()

    held = await world.bridge.held(SYSTEM_ACTOR, world.item)

    assert held.from_sources == {("open_library", "cover-1")}
    assert held.has_cover is False


async def test_an_item_with_a_cover_says_so() -> None:
    """Whatever the cover is, an own photo or a kept picture."""
    world = _World()
    await world.attach(cover=True)

    assert (await world.bridge.held(SYSTEM_ACTOR, world.item)).has_cover is True


async def test_removing_deletes_the_files_and_skips_any_already_gone() -> None:
    """A file the person deleted first does not stop the others going."""
    world = _World()
    gone = uuid.uuid4()
    kept = await world.attach(provider="open_library", ref="cover-1")

    await world.bridge.remove(SYSTEM_ACTOR, [gone, kept.id])

    assert (await world.bridge.held(SYSTEM_ACTOR, world.item)).from_sources == set()
