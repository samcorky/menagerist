"""An `AreaLookup` that answers from a list given to it, touching no network."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.modules.system.domain.places import AreaMatch


class InMemoryAreaLookup:
    """Finds the areas whose label holds the text."""

    def __init__(self, areas: Sequence[AreaMatch] = ()) -> None:
        self._areas = list(areas)
        self.asked: list[str] = []

    async def search(self, text: str) -> list[AreaMatch]:
        """Return the areas whose label contains `text`, whatever its case."""
        self.asked.append(text)
        return [a for a in self._areas if text.casefold() in a.label.casefold()]
