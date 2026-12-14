"""Outlines for enrichment, from the area lookup."""

import pytest

from app.entrypoints.api.shared.bridges.enrichment_area_outlines import (
    LookedUpAreaOutlines,
    get_enrichment_area_outlines,
)
from app.modules.system.adapters.platform.in_memory_area_lookup import (
    InMemoryAreaLookup,
)
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    AreaMatch,
)

_OUTLINE = ((((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0), (0.0, 0.0)),),)


async def test_the_outline_round_the_point_is_given() -> None:
    """Asked by the place's name and country."""
    areas = InMemoryAreaLookup([AreaMatch(label="Town, Country", outline=_OUTLINE)])
    outlines = get_enrichment_area_outlines(areas)

    assert await outlines.around("Town, County, Country", 1, 1) == _OUTLINE
    assert await outlines.around("Town, County, Country", 9, 9) is None
    assert areas.asked == ["Town, Country", "Town, Country"]


class _Down:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def search(self, text: str) -> list[AreaMatch]:
        raise self._error


@pytest.mark.parametrize(
    "areas",
    [
        None,
        _Down(AddressLookupBusyError("wait")),
        _Down(AddressLookupUnavailableError("down")),
    ],
    ids=["off", "busy", "unreachable"],
)
async def test_an_outline_that_cannot_be_had_is_no_error(areas: _Down | None) -> None:
    """The place is still written without it."""
    assert await LookedUpAreaOutlines(areas).around("Town", 1, 1) is None
