from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.places import (
    MAX_PLACE_TEXT,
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
class LookUpPlacesQuery:
    """The name or address a person typed."""

    text: str


class LookUpPlaces(UseCase[LookUpPlacesQuery, list[PlaceMatch]]):
    """Find places by name or address, for the person to choose from."""

    access: ClassVar[Access] = OwnAccount()

    def __init__(self, guard: AccessGuard, *, geocoder: Geocoder | None) -> None:
        self._guard = guard
        self._geocoder = geocoder

    async def _handle(self, query: LookUpPlacesQuery, actor: Actor) -> list[PlaceMatch]:
        """Return the best matches, best first.

        Raises:
            AddressLookupOffError: If no lookup service is set up.
            InvalidPlaceQueryError: If there is nothing to look up.
        """
        if self._geocoder is None:
            msg = "Address lookup is not set up."
            raise AddressLookupOffError(msg)
        text = query.text.strip()
        if not text or len(text) > MAX_PLACE_TEXT:
            msg = f"Type up to {MAX_PLACE_TEXT} characters to look up."
            raise InvalidPlaceQueryError(msg)
        return await self._geocoder.search(text)
