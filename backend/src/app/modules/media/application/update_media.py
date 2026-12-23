import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.record_media_history import record_media
from app.modules.media.domain import media_history
from app.modules.media.domain.errors import MediaAssetNotFoundError
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_history import Origin
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.log_safe import loggable

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UpdateMediaCommand:
    """Request to update an editable media attribute."""

    asset_id: uuid.UUID
    filename: str
    # Set by an undo: why, which run and which entry it puts back.
    origin: Origin | None = None


class UpdateMedia(CommandHandler[MediaUnitOfWork, UpdateMediaCommand, MediaAsset]):
    """Update a media asset's editable metadata."""

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    async def _handle(self, command: UpdateMediaCommand, actor: Actor) -> MediaAsset:
        """Persist the new filename for a media asset."""
        async with self._uow as repos:
            asset = await repos.assets.get(command.asset_id, scope=self.scope(actor))
            if asset is None:
                raise MediaAssetNotFoundError(
                    f"Media asset {command.asset_id} not found"
                )
            self._guard.assert_can_modify(actor, asset.owner_id)
            was = asset.filename
            asset.rename(command.filename)
            await repos.assets.save(asset)
            if asset.filename != was:
                for attachment in await repos.attachments.list_for_asset(
                    asset.id, scope=self.scope(actor)
                ):
                    await record_media(
                        repos,
                        actor,
                        media_history.updated(
                            asset,
                            attachment.target_type,
                            attachment.target_id,
                            old={"filename": was},
                            new={"filename": asset.filename},
                        ),
                        command.origin,
                    )
            await self._uow.commit()
        logger.info(
            "media updated", asset_id=asset.id, filename=loggable(command.filename)
        )
        return asset
