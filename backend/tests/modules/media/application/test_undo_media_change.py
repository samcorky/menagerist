"""Putting back changes to the files on an item (#1328)."""

import uuid

from app.modules.media.adapters.persistence.in_memory_item_history import (
    InMemoryItemHistory,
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
from app.modules.media.application.attach_media import AttachMedia
from app.modules.media.application.clear_media_cover import ClearMediaCover
from app.modules.media.application.detach_media import DetachMedia, DetachMediaCommand
from app.modules.media.application.set_media_cover import (
    SetMediaCover,
    SetMediaCoverCommand,
)
from app.modules.media.application.undo_media_change import (
    Left,
    UndoMediaChange,
    UndoMediaChangeCommand,
    UndoMediaOutcome,
)
from app.modules.media.application.update_media import UpdateMedia, UpdateMediaCommand
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.modules.media.domain.media_history import MediaAction, MediaChange
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter


class _AllowAllTargets:
    async def can_attach(
        self, target_type: AttachmentTarget, target_id: uuid.UUID, scope: ContentFilter
    ) -> bool:
        return True


class _AllowAll:
    async def check(self, target: AttachmentTarget, asset: MediaAsset) -> None:
        pass


class World:
    """In-memory files on one item, and the undo."""

    def __init__(self) -> None:
        self.assets = InMemoryMediaAssetRepository()
        self.attachments = InMemoryMediaAttachmentRepository(self.assets)
        self.history = InMemoryItemHistory()
        repos = make_in_memory_repos(
            assets=self.assets, attachments=self.attachments, history=self.history
        )
        self.uow = create_in_memory_media_uow(repos)
        guard = InMemoryAccessGuard()
        self.storage = storage = InMemoryMediaStorage()
        self.detach = DetachMedia(self.uow, guard, storage)
        self.update = UpdateMedia(self.uow, guard)
        self.set_cover = SetMediaCover(self.uow, guard)
        self.undo = UndoMediaChange(
            self.uow,
            guard,
            attach=AttachMedia(
                self.uow, guard, storage, _AllowAll(), _AllowAllTargets()
            ),
            detach=self.detach,
            update=self.update,
            set_cover=self.set_cover,
            clear_cover=ClearMediaCover(self.uow, guard),
        )
        self.node_id = uuid.uuid4()

    async def attached(
        self, name: str = "a.jpg", key: AttachmentKey | None = None
    ) -> MediaAsset:
        """A file attached to the item."""
        asset = MediaAsset.create(
            owner_id=SYSTEM_ACTOR.id,
            filename=name,
            content_type="image/jpeg",
            size=10,
            sha256=f"hash-{name}",
        )
        asset.promote()
        await self.assets.add(asset)
        self.storage._files[(asset.id, "attached")] = b"data"
        await self.attachments.add(
            MediaAttachment.for_target(
                asset_id=asset.id,
                target_type=AttachmentTarget.NODE,
                target_id=self.node_id,
                attribute_key=key,
            )
        )
        return asset

    def newest(self) -> MediaChange:
        """The most recent recorded change."""
        return self.history.recorded[-1][0]

    async def held(self, asset: MediaAsset) -> list[MediaAttachment]:
        """The file's attachments on the item."""
        found = await self.attachments.list_for_target(
            AttachmentTarget.NODE, self.node_id, scope=ContentFilter.everyone()
        )
        return [a for a in found if a.asset_id == asset.id]

    async def undo_it(
        self, change: MediaChange, asset: MediaAsset, run_id: uuid.UUID | None = None
    ) -> UndoMediaOutcome:
        """Undo a recorded change as the entry `uuid7`."""
        return await self.undo.handle(
            UndoMediaChangeCommand(
                entry_id=uuid.uuid7(),
                action=change.action,
                asset_id=asset.id,
                target_type=AttachmentTarget.NODE,
                target_id=self.node_id,
                changes=change.changes,
                run_id=run_id,
            ),
            SYSTEM_ACTOR,
        )


async def test_a_removed_file_comes_back_and_can_be_taken_off_again() -> None:
    """The file was orphaned on removal; undoing reclaims it, recorded as an undo."""
    world = World()
    asset = await world.attached()
    await world.detach.handle(
        DetachMediaCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )
    stored = await world.assets.get(asset.id, scope=ContentFilter.everyone())
    assert stored is not None
    assert stored.status is MediaStatus.ORPHANED
    assert world.storage._files.get((asset.id, "orphaned")) == b"data"

    outcome = await world.undo_it(world.newest(), asset)

    assert outcome.reversed
    assert len(await world.held(asset)) == 1
    assert stored.status == MediaStatus("attached")
    assert world.storage._files.get((asset.id, "attached")) == b"data"
    undone = world.newest()
    assert undone.action is MediaAction.ADDED
    assert undone.origin.cause == "undo"


async def test_a_removed_cover_comes_back_as_the_cover() -> None:
    """The cover flag the file had is restored with it."""
    world = World()
    asset = await world.attached(key=AttachmentKey.COVER)
    await world.detach.handle(
        DetachMediaCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
            attribute_key=AttachmentKey.COVER,
        ),
        SYSTEM_ACTOR,
    )

    await world.undo_it(world.newest(), asset)

    assert [a.attribute_key for a in await world.held(asset)] == [AttachmentKey.COVER]


async def test_a_removed_file_that_is_gone_or_back_is_left() -> None:
    """Nothing to put back where the file was cleaned up, or is already on the item."""
    world = World()
    asset = await world.attached()
    await world.detach.handle(
        DetachMediaCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )
    change = world.newest()
    await world.undo_it(change, asset)

    again = await world.undo_it(change, asset)
    await world.assets.delete(asset.id)
    gone = await world.undo_it(change, asset)

    assert again.skipped == (("file", Left.CHANGED_SINCE),)
    assert gone.skipped == (("file", Left.CHANGED_SINCE),)


async def test_an_added_file_is_taken_off() -> None:
    """Undoing an addition detaches it; with none left it is orphaned."""
    world = World()
    asset = await world.attached()
    added = MediaChange(
        action=MediaAction.ADDED,
        asset_id=asset.id,
        target_type=AttachmentTarget.NODE,
        target_id=world.node_id,
        changes={"filename": {"new": "a.jpg"}},
    )

    outcome = await world.undo_it(added, asset)
    again = await world.undo_it(added, asset)

    assert outcome.reversed
    assert await world.held(asset) == []
    assert again.skipped == (("file", Left.CHANGED_SINCE),)


async def test_a_rename_is_put_back_only_while_the_name_is_unchanged() -> None:
    """Per field, as for an item."""
    world = World()
    asset = await world.attached("old.jpg")
    await world.update.handle(
        UpdateMediaCommand(asset_id=asset.id, filename="new.jpg"), SYSTEM_ACTOR
    )
    renamed = world.newest()

    done = await world.undo_it(renamed, asset)
    assert done.restored == ("filename",)
    assert asset.filename == "old.jpg"

    await world.update.handle(
        UpdateMediaCommand(asset_id=asset.id, filename="third.jpg"), SYSTEM_ACTOR
    )
    left = await world.undo_it(renamed, asset)
    assert left.skipped == (("filename", Left.CHANGED_SINCE),)


async def test_a_cover_change_is_put_back_and_left_when_changed_since() -> None:
    """Undoing 'became the cover' clears it; undoing 'stopped' sets it again."""
    world = World()
    asset = await world.attached()
    await world.set_cover.handle(
        SetMediaCoverCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )
    became = world.newest()

    cleared = await world.undo_it(became, asset)
    assert cleared.restored == ("cover",)
    assert [a.attribute_key for a in await world.held(asset)] == [None]

    stopped = world.newest()
    set_again = await world.undo_it(stopped, asset)
    assert set_again.restored == ("cover",)
    assert [a.attribute_key for a in await world.held(asset)] == [AttachmentKey.COVER]

    left = await world.undo_it(became, asset)  # it became the cover; it is one now
    assert left.restored == ("cover",)  # the held state matches 'new' again


async def test_changes_to_a_file_that_is_off_the_item_are_left() -> None:
    """A rename or cover change of a file off the item has nothing to act on."""
    world = World()
    asset = await world.attached()
    change = MediaChange(
        action=MediaAction.UPDATED,
        asset_id=asset.id,
        target_type=AttachmentTarget.NODE,
        target_id=world.node_id,
        changes={
            "filename": {"old": "a", "new": "b"},
            "cover": {"old": False, "new": True},
        },
    )
    (held,) = await world.held(asset)
    await world.attachments.delete(held.id)

    outcome = await world.undo_it(change, asset)

    assert {name for name, _ in outcome.skipped} == {"filename", "cover"}


async def test_a_cover_changed_since_is_left() -> None:
    """The file is not the cover any more, so 'became the cover' is not undone."""
    world = World()
    asset = await world.attached()
    await world.set_cover.handle(
        SetMediaCoverCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )
    became = world.newest()
    await world.undo_it(became, asset)

    outcome = await world.undo_it(became, asset)

    assert outcome.skipped == (("cover", Left.CHANGED_SINCE),)
