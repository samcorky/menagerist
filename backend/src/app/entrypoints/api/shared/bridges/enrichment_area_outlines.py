"""The enrichment module's way to a place's outline: the area lookup, where it is on."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.modules.system.adapters.api.area_lookup_dependencies import get_area_lookup
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    areas_round,
    outline_query,
)
from app.modules.system.ports.area_lookup import AreaLookup  # noqa: TC001

if TYPE_CHECKING:
    from app.shared_kernel.outline import Outline


class LookedUpAreaOutlines:
    """`AreaOutlines` over the area lookup an administrator turned on."""

    def __init__(self, areas: AreaLookup | None) -> None:
        self._areas = areas

    async def around(self, label: str, lat: float, lon: float) -> Outline | None:
        """Return the first matching outline the point is in, if one can be had."""
        if self._areas is None:
            return None
        try:
            found = await self._areas.search(outline_query(label))
        except AddressLookupBusyError, AddressLookupUnavailableError:
            return None
        return next((area.outline for area in areas_round(found, lat, lon)), None)


def get_enrichment_area_outlines(
    areas: Annotated[AreaLookup | None, Depends(get_area_lookup)],
) -> LookedUpAreaOutlines:
    """The outlines a person's apply may ask for."""
    return LookedUpAreaOutlines(areas)
