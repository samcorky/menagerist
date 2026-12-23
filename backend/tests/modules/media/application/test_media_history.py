"""A change to an item's pictures and files is recorded for its history."""

import uuid
from typing import TYPE_CHECKING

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
from app.modules.media.application.attach_media import AttachMedia, AttachMediaCommand
from app.modules.media.application.clear_media_cover import (
    ClearMediaCover,
    ClearMediaCoverCommand,
)
from app.modules.media.application.delete_media import DeleteMedia, DeleteMediaCommand
from app.modules.media.application.detach_media import DetachMedia, DetachMediaCommand
from app.modules.media.application.set_media_cover import (
    SetMediaCover,
    SetMediaCoverCommand,
)
from app.modules.media.application.update_media import UpdateMedia, UpdateMediaCommand
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.modules.media.domain.media_history import MediaAction
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from app.shared_kernel.content_filter import ContentFilter


class _AllowAllTargets:
    async def can_attach(
        self, target_type: AttachmentTarget, target_id: uuid.UUID, scope: ContentFilter
    ) -> bool:
        return True


class _AllowAll:
    async def check(self, target: AttachmentTarget, asset: MediaAsset) -> None:
        pass


class _World:
    """In-memory media with a recorder, and the use cases that change it."""

    def __init__(self, *, history: bool = True) -> None:
        self.assets = InMemoryMediaAssetRepository()
        self.attachments = InMemoryMediaAttachmentRepository(self.assets)
        self.history = InMemoryItemHistory()
        repos = make_in_memory_repos(
            assets=self.assets,
            attachments=self.attachments,
            history=self.history if history else None,
        )
        self.uow = create_in_memory_media_uow(repos)
        self.guard = InMemoryAccessGuard()
        self.storage = InMemoryMediaStorage()
        self.node_id = uuid.uuid4()

    async def asset(self, name: str = "a.jpg", *, attached: bool = True) -> MediaAsset:
        asset = MediaAsset.create(
            owner_id=SYSTEM_ACTOR.id,
            filename=name,
            content_type="image/jpeg",
            size=10,
            sha256=f"hash-{name}",
        )
        if attached:
            asset.promote()
        await self.assets.add(asset)
        return asset

    async def attach(
        self, asset: MediaAsset, key: AttachmentKey | None = None
    ) -> MediaAttachment:
        attachment = MediaAttachment.for_target(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=self.node_id,
            attribute_key=key,
        )
        await self.attachments.add(attachment)
        return attachment

    def actions(self) -> list[tuple[MediaAction, dict[str, object]]]:
        return [(c.action, dict(c.changes)) for c, _ in self.history.recorded]


async def test_attaching_a_file_records_what_it_is() -> None:
    """Attaching a file records what it is."""
    world = _World()
    asset = await world.asset()
    use_case = AttachMedia(
        world.uow, world.guard, world.storage, _AllowAll(), _AllowAllTargets()
    )

    await use_case.handle(
        AttachMediaCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
            attribute_key=AttachmentKey.COVER,
        ),
        SYSTEM_ACTOR,
    )

    ((change, actor),) = world.history.recorded
    assert change.action is MediaAction.ADDED
    assert change.asset_id == asset.id
    assert change.target_id == world.node_id
    assert actor is SYSTEM_ACTOR
    assert change.changes == {
        "filename": {"new": "a.jpg"},
        "content_type": {"new": "image/jpeg"},
        "size": {"new": 10},
        "sha256": {"new": "hash-a.jpg"},
        "cover": {"new": True},
    }


async def test_detaching_a_file_keeps_what_it_was() -> None:
    """Detaching a file keeps what it was."""
    world = _World()
    asset = await world.asset()
    await world.attach(asset, AttachmentKey.COVER)
    world.storage._files[(asset.id, "attached")] = b"data"

    await DetachMedia(world.uow, world.guard, world.storage).handle(
        DetachMediaCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
            attribute_key=AttachmentKey.COVER,
        ),
        SYSTEM_ACTOR,
    )

    ((change, _),) = world.history.recorded
    assert change.action is MediaAction.REMOVED
    assert change.changes["filename"] == {"old": "a.jpg"}
    assert change.changes["cover"] == {"old": True}


async def test_a_new_cover_records_both_files() -> None:
    """A new cover records both files."""
    world = _World()
    old, new = await world.asset("old.jpg"), await world.asset("new.jpg")
    await world.attach(old, AttachmentKey.COVER)
    await world.attach(new)

    await SetMediaCover(world.uow, world.guard).handle(
        SetMediaCoverCommand(
            asset_id=new.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )

    assert world.actions() == [
        (MediaAction.UPDATED, {"cover": {"old": True, "new": False}}),
        (MediaAction.UPDATED, {"cover": {"old": False, "new": True}}),
    ]
    assert [c.asset_id for c, _ in world.history.recorded] == [old.id, new.id]


async def test_a_previous_cover_with_no_file_is_not_recorded() -> None:
    """A cover whose asset is gone is cleared without an entry for it."""
    world = _World()
    new = await world.asset("new.jpg")
    await world.attach(new)
    await world.attachments.add(
        MediaAttachment.for_target(
            asset_id=uuid.uuid4(),
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
            attribute_key=AttachmentKey.COVER,
        )
    )

    await SetMediaCover(world.uow, world.guard).handle(
        SetMediaCoverCommand(
            asset_id=new.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )

    assert world.actions() == [
        (MediaAction.UPDATED, {"cover": {"old": False, "new": True}})
    ]


async def test_setting_the_cover_it_already_is_records_nothing() -> None:
    """Setting the cover it already is records nothing."""
    world = _World()
    asset = await world.asset()
    await world.attach(asset, AttachmentKey.COVER)

    await SetMediaCover(world.uow, world.guard).handle(
        SetMediaCoverCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )

    assert world.history.recorded == []


async def test_clearing_the_cover_is_recorded() -> None:
    """Clearing the cover is recorded."""
    world = _World()
    asset = await world.asset()
    await world.attach(asset, AttachmentKey.COVER)

    await ClearMediaCover(world.uow, world.guard).handle(
        ClearMediaCoverCommand(
            asset_id=asset.id,
            target_type=AttachmentTarget.NODE,
            target_id=world.node_id,
        ),
        SYSTEM_ACTOR,
    )

    assert world.actions() == [
        (MediaAction.UPDATED, {"cover": {"old": True, "new": False}})
    ]


async def test_renaming_records_each_place_the_file_is_kept() -> None:
    """Renaming records each place the file is kept."""
    world = _World()
    asset = await world.asset("a.jpg")
    await world.attach(asset)
    other = MediaAttachment.for_target(
        asset_id=asset.id, target_type=AttachmentTarget.EDGE, target_id=uuid.uuid4()
    )
    await world.attachments.add(other)

    await UpdateMedia(world.uow, world.guard).handle(
        UpdateMediaCommand(asset_id=asset.id, filename="b.jpg"), SYSTEM_ACTOR
    )

    assert {c.target_type for c, _ in world.history.recorded} == {
        AttachmentTarget.NODE,
        AttachmentTarget.EDGE,
    }
    assert all(
        c.changes == {"filename": {"old": "a.jpg", "new": "b.jpg"}}
        for c, _ in world.history.recorded
    )


async def test_renaming_to_the_same_name_records_nothing() -> None:
    """Renaming to the same name records nothing."""
    world = _World()
    asset = await world.asset("a.jpg")
    await world.attach(asset)

    await UpdateMedia(world.uow, world.guard).handle(
        UpdateMediaCommand(asset_id=asset.id, filename="a.jpg"), SYSTEM_ACTOR
    )

    assert world.history.recorded == []


async def test_deleting_a_file_records_its_removal_everywhere() -> None:
    """Deleting a file records its removal everywhere."""
    world = _World()
    asset = await world.asset()
    await world.attach(asset, AttachmentKey.COVER)

    await DeleteMedia(world.uow, world.guard, world.storage).handle(
        DeleteMediaCommand(asset_id=asset.id), SYSTEM_ACTOR
    )

    ((change, _),) = world.history.recorded
    assert change.action is MediaAction.REMOVED
    assert change.changes["cover"] == {"old": True}


async def test_nothing_is_recorded_where_no_history_is_kept() -> None:
    """Nothing is recorded where no history is kept."""
    world = _World(history=False)
    asset = await world.asset()
    await world.attach(asset)

    await UpdateMedia(world.uow, world.guard).handle(
        UpdateMediaCommand(asset_id=asset.id, filename="b.jpg"), SYSTEM_ACTOR
    )

    assert world.history.recorded == []
