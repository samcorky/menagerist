"""Turning the name of a place into its outline."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.system.domain.places import AreaMatch


class AreaLookup(Protocol):
    """A service that knows where places begin and end."""

    async def search(self, text: str) -> list[AreaMatch]:
        """Return the areas that best match `text`, best first.

        Raises:
            AddressLookupUnavailableError: If the service cannot answer.
            AddressLookupBusyError: If it is being asked too fast.
        """
        ...
