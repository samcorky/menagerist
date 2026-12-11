"""Turning a name or address into a point, and a point into an address."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.system.domain.places import PlaceMatch


class Geocoder(Protocol):
    """A service that knows where places are."""

    async def search(self, text: str) -> list[PlaceMatch]:
        """Return the places that best match `text`, best first.

        Raises:
            AddressLookupUnavailableError: If the service cannot answer.
            AddressLookupBusyError: If it is being asked too fast.
        """
        ...

    async def reverse(self, lat: float, lon: float) -> PlaceMatch | None:
        """Return the address nearest the point, or None where there is none.

        Raises:
            AddressLookupUnavailableError: If the service cannot answer.
            AddressLookupBusyError: If it is being asked too fast.
        """
        ...
