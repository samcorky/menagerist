from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, kw_only=True)
class FoundPlace:
    """Where an address is, and what the lookup service calls it."""

    lat: float
    lon: float
    label: str


class PlaceLookup(Protocol):
    """Finds the place an address names, for a column of addresses in a file."""

    async def find(self, text: str) -> FoundPlace | None:
        """Return the best match for `text`, or None where nothing matches.

        Raises:
            InvalidImportFileError: Address lookup is not set up.
            PlaceLookupUnavailableError: The service is busy or cannot be reached.
        """
        ...
