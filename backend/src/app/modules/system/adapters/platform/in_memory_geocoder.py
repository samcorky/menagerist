"""A `Geocoder` that answers from a list given to it, touching no network."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.modules.system.domain.places import PlaceMatch


class InMemoryGeocoder:
    """Finds the places whose label holds the text; the first one at a point."""

    def __init__(self, places: Sequence[PlaceMatch] = ()) -> None:
        self._places = list(places)
        self.asked: list[str] = []

    async def search(self, text: str) -> list[PlaceMatch]:
        """Return the places whose label contains `text`, whatever its case."""
        self.asked.append(text)
        return [p for p in self._places if text.casefold() in p.label.casefold()]

    async def reverse(self, lat: float, lon: float) -> PlaceMatch | None:
        """Return the place at exactly this point, if there is one."""
        self.asked.append(f"{lat},{lon}")
        return next(
            (p for p in self._places if (p.lat, p.lon) == (lat, lon)),
            None,
        )
