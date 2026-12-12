"""Let an import find the places its address columns name, through address lookup."""

from app.modules.system.adapters.api.geocoder_dependencies import get_geocoder
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
)
from app.modules.transfer.domain.errors import (
    InvalidImportFileError,
    PlaceLookupUnavailableError,
)
from app.modules.transfer.ports.place_lookup import FoundPlace, PlaceLookup


class GeocodedPlaces:
    """`PlaceLookup` over the address lookup service an administrator has set up."""

    async def find(self, text: str) -> FoundPlace | None:
        """Return the best match for `text`, or None where nothing matches."""
        geocoder = await get_geocoder()
        if geocoder is None:
            msg = "Address lookup is not set up, so an address column cannot be used."
            raise InvalidImportFileError(msg)
        try:
            matches = await geocoder.search(text)
        except (AddressLookupBusyError, AddressLookupUnavailableError) as error:
            msg = f"Addresses cannot be looked up just now: {error}"
            raise PlaceLookupUnavailableError(msg) from error
        if not matches:
            return None
        best = matches[0]
        return FoundPlace(lat=best.lat, lon=best.lon, label=best.label)


def get_place_lookup() -> PlaceLookup:
    """The place lookup an import uses."""
    return GeocodedPlaces()
