from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.places import (
    AddressLookupOffError,
    InvalidPlaceQueryError,
    PlaceMatch,
)
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.system.ports.geocoder import Geocoder
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class DescribePlaceQuery:
    """A point to find the address of."""

    lat: float
    lon: float


class DescribePlace(UseCase[DescribePlaceQuery, PlaceMatch | None]):
    """Find the address nearest a point."""

    access: ClassVar[Access] = OwnAccount()

    def __init__(self, guard: AccessGuard, *, geocoder: Geocoder | None) -> None:
        self._guard = guard
        self._geocoder = geocoder

    async def _handle(
        self, query: DescribePlaceQuery, actor: Actor
    ) -> PlaceMatch | None:
        """Return the address, or None where there is none, such as at sea.

        Raises:
            AddressLookupOffError: If no lookup service is set up.
            InvalidPlaceQueryError: If the position is not on the globe.
        """
        if self._geocoder is None:
            msg = "Address lookup is not set up."
            raise AddressLookupOffError(msg)
        if not (-90 <= query.lat <= 90 and -180 <= query.lon <= 180):
            msg = "That position is not on the globe."
            raise InvalidPlaceQueryError(msg)
        return await self._geocoder.reverse(query.lat, query.lon)
