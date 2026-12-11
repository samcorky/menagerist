import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.application.stored_location import (
    restore_original,
    strip_stored_location,
)
from app.modules.media.domain.errors import MediaAssetNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.media.ports.image_processor import ImageProcessorPort  # noqa: TC001
from app.modules.media.ports.media_storage import MediaStoragePort  # noqa: TC001
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RemoveMediaLocationCommand:
    """Request to take where a picture was taken out of its file."""

    asset_id: uuid.UUID


class RemoveMediaLocation(
    CommandHandler[MediaUnitOfWork, RemoveMediaLocationCommand, None]
):
    """Remove the location from one stored picture. It cannot be undone."""

    access: ClassVar[Access] = Content(MediaPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: MediaUnitOfWork,
        guard: AccessGuard,
        storage: MediaStoragePort,
        image_processor: ImageProcessorPort,
    ) -> None:
        super().__init__(uow, guard)
        self._storage = storage
        self._image_processor = image_processor

    async def _handle(self, command: RemoveMediaLocationCommand, actor: Actor) -> None:
        """Rewrite the file and record its new size and hash together.

        A file that records no location is left as it is.
        """
        async with self._uow as repos:
            asset = await repos.assets.get(command.asset_id, scope=self.scope(actor))
            if asset is None:
                raise MediaAssetNotFoundError(
                    f"Media asset {command.asset_id} not found"
                )
            self._guard.assert_can_modify(actor, asset.owner_id)
            if not asset.content_type.startswith("image/"):
                return
            stripped = await strip_stored_location(
                self._storage, self._image_processor, asset.id, asset.status
            )
            if stripped is None:
                if asset.position is not None:
                    asset.record_position(None)
                    await repos.assets.save(asset)
                    await self._uow.commit()
                return
            original, size, sha256 = stripped
            try:
                asset.replace_content(size=size, sha256=sha256)
                asset.record_position(None)
                await repos.assets.save(asset)
                await self._uow.commit()
            except BaseException:
                # The record still describes the old file, so it must stay that file.
                await restore_original(self._storage, asset.id, asset.status, original)
                raise
        logger.info("media location removed", asset_id=asset.id)
