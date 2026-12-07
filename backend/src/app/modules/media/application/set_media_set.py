import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.domain.errors import (
    MediaAssetNotFoundError,
    MediaAttachmentNotFoundError,
)
from app.modules.media.domain.media_attachment import AttachmentTarget, MediaAttachment
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class SetMediaSetCommand:
    """Move an attached file into a set of its target's media, or out of any set."""

    asset_id: uuid.UUID
    target_type: AttachmentTarget
    target_id: uuid.UUID
    field_key: str | None


class SetMediaSet(CommandHandler[MediaUnitOfWork, SetMediaSetCommand, MediaAttachment]):
    """Change which set an attached file belongs to.

    A set is named by the key of a media field of the target's item type; none is the
    default set. Only the set changes: the cover marker stays as it is, and so does the
    file. Whether the key names a field of the item's type is the page's concern, as an
    item's media is kept when its type loses a field.
    """

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    async def _handle(
        self, command: SetMediaSetCommand, actor: Actor
    ) -> MediaAttachment:
        """Move `asset_id`'s attachment on the target into `field_key`'s set."""
        async with self._uow as repos:
            scope = self.scope(actor)
            asset = await repos.assets.get(command.asset_id, scope=scope)
            if asset is None:
                msg = f"Media asset {command.asset_id} not found"
                raise MediaAssetNotFoundError(msg)
            self._guard.assert_can_modify(actor, asset.owner_id)

            await repos.attachments.lock_target(command.target_type, command.target_id)
            candidates = await repos.attachments.list_for_target(
                command.target_type, command.target_id, scope=scope
            )
            attachment = next(
                (c for c in candidates if c.asset_id == command.asset_id), None
            )
            if attachment is None:
                msg = f"{command.target_type} attachment not found: {command.asset_id}"
                raise MediaAttachmentNotFoundError(msg)

            attachment.move_to_set(command.field_key)
            await repos.attachments.update(attachment)
            await self._uow.commit()

        logger.info(
            "media set changed",
            asset_id=command.asset_id,
            target_type=command.target_type.value,
            target_id=command.target_id,
            field_key=command.field_key,
        )
        return attachment
