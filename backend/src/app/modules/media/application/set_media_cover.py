import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.record_media_history import record_media
from app.modules.media.domain import media_history
from app.modules.media.domain.errors import (
    MediaAssetNotFoundError,
    MediaAttachmentNotFoundError,
    UnsupportedMediaTypeError,
)
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.modules.media.domain.media_history import Origin
from app.modules.media.ports.unit_of_work import MediaRepos, MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class SetMediaCoverCommand:
    """Mark an already-attached asset as the target's cover image."""

    asset_id: uuid.UUID
    target_type: AttachmentTarget
    target_id: uuid.UUID
    # Set by an undo: why, which run and which entry it puts back.
    origin: Origin | None = None


class SetMediaCover(
    CommandHandler[MediaUnitOfWork, SetMediaCoverCommand, MediaAttachment]
):
    """Atomically move the cover flag to a different attachment of the same target.

    Only one attachment per target may hold ``attribute_key='cover'`` at a
    time. Any existing cover holder has its flag cleared (not detached) in
    the same transaction as the new cover is set. Calls for one target are
    serialised, so simultaneous calls both succeed and the last one wins.
    """

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    async def _handle(
        self, command: SetMediaCoverCommand, actor: Actor
    ) -> MediaAttachment:
        """Set `asset_id`'s attachment as cover, clearing any previous cover."""
        async with self._uow as repos:
            scope = self.scope(actor)
            asset = await repos.assets.get(command.asset_id, scope=scope)
            if asset is None:
                msg = f"Media asset {command.asset_id} not found"
                raise MediaAssetNotFoundError(msg)
            self._guard.assert_can_modify(actor, asset.owner_id)
            if not asset.content_type.startswith("image/"):
                raise UnsupportedMediaTypeError(
                    f"{asset.content_type!r} cannot be used as a cover"
                )

            # Serialise per target: a concurrent call waits, then sees our result.
            await repos.attachments.lock_target(command.target_type, command.target_id)
            candidates = await repos.attachments.list_for_target(
                command.target_type, command.target_id, scope=scope
            )

            target_attachment: MediaAttachment | None = None
            for candidate in candidates:
                if candidate.asset_id == command.asset_id:
                    target_attachment = candidate
                elif candidate.attribute_key is not None:
                    candidate.clear_attribute_key()
                    await repos.attachments.update(candidate)
                    await self._record_cleared(repos, candidate, command, actor)

            if target_attachment is None:
                msg = f"{command.target_type} attachment not found: {command.asset_id}"
                raise MediaAttachmentNotFoundError(msg)

            was_cover = target_attachment.attribute_key is AttachmentKey.COVER
            target_attachment.mark_as_cover()
            await repos.attachments.update(target_attachment)
            if not was_cover:
                await record_media(
                    repos,
                    actor,
                    media_history.updated(
                        asset,
                        command.target_type,
                        command.target_id,
                        old={"cover": False},
                        new={"cover": True},
                    ),
                    command.origin,
                )
            await self._uow.commit()

        logger.info(
            "media cover set",
            asset_id=command.asset_id,
            target_type=command.target_type.value,
            target_id=command.target_id,
        )
        return target_attachment

    async def _record_cleared(
        self,
        repos: MediaRepos,
        cleared: MediaAttachment,
        command: SetMediaCoverCommand,
        actor: Actor,
    ) -> None:
        """Note that the previous cover is no longer the cover."""
        previous = await repos.assets.get(cleared.asset_id, scope=self.scope(actor))
        if previous is not None:
            await record_media(
                repos,
                actor,
                media_history.updated(
                    previous,
                    command.target_type,
                    command.target_id,
                    old={"cover": True},
                    new={"cover": False},
                ),
                command.origin,
            )
