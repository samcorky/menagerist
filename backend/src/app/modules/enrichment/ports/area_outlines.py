"""The outline of a place, as enrichment asks for it."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.shared_kernel.outline import Outline


class AreaOutlines(Protocol):
    """Finds the outline round a named point."""

    async def around(self, label: str, lat: float, lon: float) -> Outline | None:
        """Return the outline of the place `label` that the point is in, if any.

        An outline is extra detail: none, never an error, when it cannot be had.
        """
        ...
