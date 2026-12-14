"""Looking places up: only when set up, and only for something to look up."""

import uuid

import pytest

from app.modules.system.adapters.platform.in_memory_area_lookup import (
    InMemoryAreaLookup,
)
from app.modules.system.adapters.platform.in_memory_geocoder import InMemoryGeocoder
from app.modules.system.application.describe_place import (
    DescribePlace,
    DescribePlaceQuery,
)
from app.modules.system.application.look_up_areas import LookUpAreas, LookUpAreasQuery
from app.modules.system.application.look_up_places import (
    LookUpPlaces,
    LookUpPlacesQuery,
)
from app.modules.system.domain.places import (
    AddressLookupOffError,
    AreaMatch,
    InvalidPlaceQueryError,
    PlaceMatch,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

TRURO = PlaceMatch(lat=50.26, lon=-5.05, label="Truro, Cornwall")
PERSON = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))


async def test_places_are_found_by_what_was_typed() -> None:
    """The words are tidied and handed to the service."""
    geocoder = InMemoryGeocoder([TRURO])
    use_case = LookUpPlaces(InMemoryAccessGuard(), geocoder=geocoder)

    found = await use_case.handle(LookUpPlacesQuery(text=" truro "), PERSON)

    assert found == [TRURO]
    assert geocoder.asked == ["truro"]


async def test_an_address_is_found_for_a_point() -> None:
    """Or nothing, where there is none."""
    use_case = DescribePlace(InMemoryAccessGuard(), geocoder=InMemoryGeocoder([TRURO]))

    assert await use_case.handle(DescribePlaceQuery(lat=50.26, lon=-5.05), PERSON)
    assert await use_case.handle(DescribePlaceQuery(lat=0, lon=0), PERSON) is None


@pytest.mark.parametrize("text", ["", "   ", "x" * 201])
async def test_nothing_or_too_much_to_look_up_is_refused(text: str) -> None:
    """Nothing is sent."""
    geocoder = InMemoryGeocoder()
    use_case = LookUpPlaces(InMemoryAccessGuard(), geocoder=geocoder)

    with pytest.raises(InvalidPlaceQueryError):
        await use_case.handle(LookUpPlacesQuery(text=text), PERSON)
    assert geocoder.asked == []


async def test_a_point_off_the_globe_is_refused() -> None:
    """Nothing is sent."""
    use_case = DescribePlace(InMemoryAccessGuard(), geocoder=InMemoryGeocoder())

    with pytest.raises(InvalidPlaceQueryError):
        await use_case.handle(DescribePlaceQuery(lat=91, lon=0), PERSON)


async def test_nothing_is_looked_up_until_a_service_is_set() -> None:
    """Off by default."""
    guard = InMemoryAccessGuard()

    with pytest.raises(AddressLookupOffError):
        await LookUpPlaces(guard, geocoder=None).handle(
            LookUpPlacesQuery(text="x"), PERSON
        )
    with pytest.raises(AddressLookupOffError):
        await DescribePlace(guard, geocoder=None).handle(
            DescribePlaceQuery(lat=0, lon=0), PERSON
        )


@pytest.mark.parametrize("text", ["", "x" * 201])
async def test_an_area_needs_a_name_to_look_up(text: str) -> None:
    """Nothing is sent otherwise; the words are tidied."""
    areas = InMemoryAreaLookup()
    use_case = LookUpAreas(InMemoryAccessGuard(), areas=areas)

    with pytest.raises(InvalidPlaceQueryError):
        await use_case.handle(LookUpAreasQuery(text=text), PERSON)
    assert await use_case.handle(LookUpAreasQuery(text=" wood "), PERSON) == []
    assert areas.asked == ["wood"]


async def test_areas_are_not_looked_up_while_the_service_is_off() -> None:
    """Off until an administrator turns it on."""
    use_case = LookUpAreas(InMemoryAccessGuard(), areas=None)

    with pytest.raises(AddressLookupOffError):
        await use_case.handle(LookUpAreasQuery(text="wood"), PERSON)


def _square(label: str, west: float, south: float, *, hole: bool = False) -> AreaMatch:
    def ring(at: float, size: float) -> tuple[tuple[float, float], ...]:
        x, y = west + at, south + at
        return ((x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y))

    rings = (ring(0, 3), ring(1, 1)) if hole else (ring(0, 3),)
    return AreaMatch(label=label, outline=(rings,))


async def test_an_outline_is_found_round_a_known_point() -> None:
    """By the place's name and country, keeping only what the point is inside."""
    areas = InMemoryAreaLookup(
        [
            _square("Town, Elsewhere", 20, 20),
            _square("Town, Holed Country", 0, 0, hole=True),
            _square("Town, Country", 0, 0),
        ]
    )
    use_case = LookUpAreas(InMemoryAccessGuard(), areas=areas)

    found = await use_case.handle(
        LookUpAreasQuery(text="Town, County, State, Country", around=(1.5, 1.5)),
        PERSON,
    )

    assert areas.asked == ["Town, Country"]
    assert [area.label for area in found] == ["Town, Country"]
