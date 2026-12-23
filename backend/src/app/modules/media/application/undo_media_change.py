"""Put back an earlier change to a file on an item: added, removed or changed."""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.media.application.attach_media import AttachMedia, AttachMediaCommand
from app.modules.media.application.clear_media_cover import (
    ClearMediaCover,
    ClearMediaCoverCommand,
)
from app.modules.media.application.detach_media import DetachMedia, DetachMediaCommand
from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.set_media_cover import (
    SetMediaCover,
    SetMediaCoverCommand,
)
from app.modules.media.application.update_media import UpdateMedia, UpdateMediaCommand
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.domain.media_history import MediaAction, Origin
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.changes import Changes
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.media.domain.media_attachment import MediaAttachment
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


class Left(StrEnum):
    """Why part of an undo was left alone."""

    CHANGED_SINCE = "changed_since"


@dataclass(kw_only=True)
class UndoMediaChangeCommand:
    """Request to put back one recorded change to a file on an item."""

    entry_id: uuid.UUID
    action: MediaAction
    asset_id: uuid.UUID
    target_id: uuid.UUID
    changes: Changes
    run_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class UndoMediaOutcome:
    """What was put back: a whole addition or removal, or named fields."""

    reversed: bool = False
    restored: tuple[str, ...] = ()
    skipped: tuple[tuple[str, Left], ...] = field(default=())


class UndoMediaChange(
    CommandHandler[MediaUnitOfWork, UndoMediaChangeCommand, UndoMediaOutcome]
):
    """Undo through the ordinary file use cases, so their rules still apply.

    Files on items only: an entry about a connection's file does not say which
    connection, so it cannot be found again.
    """

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: MediaUnitOfWork,
        guard: AccessGuard,
        *,
        attach: AttachMedia,
        detach: DetachMedia,
        update: UpdateMedia,
        set_cover: SetMediaCover,
        clear_cover: ClearMediaCover,
    ) -> None:
        super().__init__(uow, guard)
        self._attach = attach
        self._detach = detach
        self._update = update
        self._set_cover = set_cover
        self._clear_cover = clear_cover

    async def _handle(
        self, command: UndoMediaChangeCommand, actor: Actor
    ) -> UndoMediaOutcome:
        """Plan against what is held now, then apply as an undo."""
        origin = Origin(cause="undo", run_id=command.run_id, undoes=command.entry_id)
        held = await self._held(command, actor)
        if command.action is MediaAction.ADDED:
            return await self._take_off(command, actor, held, origin)
        if command.action is MediaAction.REMOVED:
            return await self._put_on(command, actor, held, origin)
        return await self._fields(command, actor, held, origin)

    async def _held(
        self, command: UndoMediaChangeCommand, actor: Actor
    ) -> list[MediaAttachment]:
        """The asset's attachments on the item, empty if it is gone."""
        async with self._uow as repos:
            scope = self.scope(actor)
            asset = await repos.assets.get(command.asset_id, scope=scope)
            if asset is None:
                return []
            self._guard.assert_can_modify(actor, asset.owner_id)
            found = await repos.attachments.list_for_target(
                AttachmentTarget.NODE, command.target_id, scope=scope
            )
        return [a for a in found if a.asset_id == command.asset_id]

    async def _take_off(
        self,
        command: UndoMediaChangeCommand,
        actor: Actor,
        held: list[MediaAttachment],
        origin: Origin,
    ) -> UndoMediaOutcome:
        if not held:
            return UndoMediaOutcome(skipped=(("file", Left.CHANGED_SINCE),))
        await self._detach.handle(
            DetachMediaCommand(
                asset_id=command.asset_id,
                target_type=AttachmentTarget.NODE,
                target_id=command.target_id,
                attribute_key=held[0].attribute_key,
                origin=origin,
            ),
            actor,
        )
        return UndoMediaOutcome(reversed=True)

    async def _put_on(
        self,
        command: UndoMediaChangeCommand,
        actor: Actor,
        held: list[MediaAttachment],
        origin: Origin,
    ) -> UndoMediaOutcome:
        # Gone for good (cleaned up) or already back: nothing to put on.
        asset_there = await self._exists(command, actor)
        if held or not asset_there:
            return UndoMediaOutcome(skipped=(("file", Left.CHANGED_SINCE),))
        was_cover = command.changes.get("cover", {}).get("old") is True
        await self._attach.handle(
            AttachMediaCommand(
                asset_id=command.asset_id,
                target_type=AttachmentTarget.NODE,
                target_id=command.target_id,
                attribute_key=AttachmentKey.COVER if was_cover else None,
                origin=origin,
            ),
            actor,
        )
        return UndoMediaOutcome(reversed=True)

    async def _exists(self, command: UndoMediaChangeCommand, actor: Actor) -> bool:
        async with self._uow as repos:
            asset = await repos.assets.get(command.asset_id, scope=self.scope(actor))
        return asset is not None

    async def _fields(
        self,
        command: UndoMediaChangeCommand,
        actor: Actor,
        held: list[MediaAttachment],
        origin: Origin,
    ) -> UndoMediaOutcome:
        restored: list[str] = []
        skipped: list[tuple[str, Left]] = []
        if not held:
            return UndoMediaOutcome(
                skipped=tuple((key, Left.CHANGED_SINCE) for key in command.changes)
            )
        if "filename" in command.changes:
            if await self._filename(command, actor, origin):
                restored.append("filename")
            else:
                skipped.append(("filename", Left.CHANGED_SINCE))
        if "cover" in command.changes:
            if await self._cover(command, actor, held, origin):
                restored.append("cover")
            else:
                skipped.append(("cover", Left.CHANGED_SINCE))
        return UndoMediaOutcome(restored=tuple(restored), skipped=tuple(skipped))

    async def _filename(
        self, command: UndoMediaChangeCommand, actor: Actor, origin: Origin
    ) -> bool:
        change = command.changes["filename"]
        async with self._uow as repos:
            asset = await repos.assets.get(command.asset_id, scope=self.scope(actor))
        if asset is None or asset.filename != change.get("new") or "old" not in change:
            return False
        await self._update.handle(
            UpdateMediaCommand(
                asset_id=command.asset_id, filename=change["old"], origin=origin
            ),
            actor,
        )
        return True

    async def _cover(
        self,
        command: UndoMediaChangeCommand,
        actor: Actor,
        held: list[MediaAttachment],
        origin: Origin,
    ) -> bool:
        change = command.changes["cover"]
        is_cover = any(a.attribute_key is AttachmentKey.COVER for a in held)
        if is_cover is not bool(change.get("new")):
            return False
        if change.get("old"):
            await self._set_cover.handle(
                SetMediaCoverCommand(
                    asset_id=command.asset_id,
                    target_type=AttachmentTarget.NODE,
                    target_id=command.target_id,
                    origin=origin,
                ),
                actor,
            )
        else:
            await self._clear_cover.handle(
                ClearMediaCoverCommand(
                    asset_id=command.asset_id,
                    target_type=AttachmentTarget.NODE,
                    target_id=command.target_id,
                    origin=origin,
                ),
                actor,
            )
        return True
