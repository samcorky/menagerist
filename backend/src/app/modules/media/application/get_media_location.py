import asyncio
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.domain.errors import MediaAssetNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.media.ports.image_processor import ImageProcessorPort  # noqa: TC001
from app.modules.media.ports.media_storage import MediaStoragePort  # noqa: TC001
from app.modules.media.ports.unit_of_work import MediaRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetMediaLocationQuery:
    """Request for where a picture says it was taken."""

    asset_id: uuid.UUID


class GetMediaLocation(
    QueryHandler[MediaRepos, GetMediaLocationQuery, tuple[float, float] | None]
):
    """Read a picture's location from its file, the source of truth for it."""

    access: ClassVar[Access] = Content(MediaPermission.ITEM_READ)

    def __init__(
        self,
        repos: MediaRepos,
        guard: AccessGuard,
        storage: MediaStoragePort,
        image_processor: ImageProcessorPort,
    ) -> None:
        super().__init__(repos, guard)
        self._storage = storage
        self._image_processor = image_processor

    async def _handle(
        self, query: GetMediaLocationQuery, actor: Actor
    ) -> tuple[float, float] | None:
        """Return (latitude, longitude), or None for a file that records none."""
        asset = await self._repos.assets.get(query.asset_id, scope=self.scope(actor))
        if asset is None:
            raise MediaAssetNotFoundError(f"Media asset {query.asset_id} not found")
        if not asset.content_type.startswith("image/"):
            return None
        data = b"".join(
            [c async for c in self._storage.retrieve(asset.id, asset.status)]
        )
        return await asyncio.to_thread(self._image_processor.read_location, data)
