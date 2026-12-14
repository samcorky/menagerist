from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.places import (
    MAX_PLACE_TEXT,
    AddressLookupOffError,
    AreaMatch,
    InvalidPlaceQueryError,
    outline_query,
)
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.outline import contains

if TYPE_CHECKING:
    from app.modules.system.ports.area_lookup import AreaLookup
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class LookUpAreasQuery:
    """The name of a place, and the point it must be round if it is a known place's."""

    text: str
    around: tuple[float, float] | None = None


class LookUpAreas(UseCase[LookUpAreasQuery, list[AreaMatch]]):
    """Find the outlines of places by name, for the person to choose from."""

    access: ClassVar[Access] = OwnAccount()

    def __init__(self, guard: AccessGuard, *, areas: AreaLookup | None) -> None:
        self._guard = guard
        self._areas = areas

    async def _handle(self, query: LookUpAreasQuery, actor: Actor) -> list[AreaMatch]:
        """Return the best matches, best first.

        Raises:
            AddressLookupOffError: If no lookup service is set up.
            InvalidPlaceQueryError: If there is nothing to look up.
        """
        if self._areas is None:
            msg = "Area lookup is not set up."
            raise AddressLookupOffError(msg)
        text = query.text.strip()
        if not text or len(text) > MAX_PLACE_TEXT:
            msg = f"Type up to {MAX_PLACE_TEXT} characters to look up."
            raise InvalidPlaceQueryError(msg)
        if query.around is None:
            return await self._areas.search(text)
        lat, lon = query.around
        found = await self._areas.search(outline_query(text))
        return [area for area in found if contains(area.outline, lat, lon)]
