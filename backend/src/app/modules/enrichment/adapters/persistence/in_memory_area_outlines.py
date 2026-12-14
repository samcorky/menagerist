"""`AreaOutlines` that answers from what it is given, touching no network."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.shared_kernel.outline import Outline


class InMemoryAreaOutlines:
    """Gives the outline held for a place's name, wherever the point is."""

    def __init__(self, outlines: Mapping[str, Outline] | None = None) -> None:
        self._outlines = dict(outlines or {})
        self.asked: list[str] = []

    async def around(self, label: str, lat: float, lon: float) -> Outline | None:
        """Return the outline held for `label`."""
        self.asked.append(label)
        return self._outlines.get(label)
