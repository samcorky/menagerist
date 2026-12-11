import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.ports.unit_of_work import MediaUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.media.ports.image_processor import ImageProcessorPort
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class BackfillMediaPositionsCommand:
    """Request to read the position of every stored picture that has none recorded."""


class BackfillMediaPositions(
    CommandHandler[MediaUnitOfWork, BackfillMediaPositionsCommand, int]
):
    """Record where already-stored pictures say they were taken.

    A one-off for pictures added before positions were kept. A picture whose file says
    nowhere stays without one, so running it again only reads those again.
    """

    access: ClassVar[Access] = System()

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

    async def _handle(
        self,
        command: BackfillMediaPositionsCommand,
        actor: Actor,
    ) -> int:
        """Return how many pictures were found to say where they were taken."""
        async with self._uow as repos:
            assets = await repos.assets.list_by_status(
                status=MediaStatus.ATTACHED, scope=ContentFilter.everyone()
            )

        found = 0
        for asset in assets:
            if asset.position is not None or not asset.content_type.startswith(
                "image/"
            ):
                continue
            data = b"".join(
                [c async for c in self._storage.retrieve(asset.id, asset.status)]
            )
            position = await asyncio.to_thread(
                self._image_processor.read_location, data
            )
            if position is None:
                continue
            asset.record_position(position)
            async with self._uow as repos:
                await repos.assets.save(asset)
                await self._uow.commit()
            found += 1
        logger.info("media positions recorded", count=found)
        return found
