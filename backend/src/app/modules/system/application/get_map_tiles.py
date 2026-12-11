from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.map_tiles import MapTiles
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetMapTilesQuery:
    """Request for the tile source maps are drawn from."""


class GetMapTiles(UseCase[GetMapTilesQuery, MapTiles | None]):
    """Tell a signed-in person where map tiles come from, if anywhere."""

    access: ClassVar[Access] = OwnAccount()

    def __init__(self, guard: AccessGuard, *, tiles: MapTiles | None) -> None:
        self._guard = guard
        self._tiles = tiles

    async def _handle(self, query: GetMapTilesQuery, actor: Actor) -> MapTiles | None:
        """Return the tile source, or None when no maps are shown."""
        return self._tiles
