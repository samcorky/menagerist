"""Looking places up: only when set up, and only for something to look up."""

import uuid

import pytest

from app.modules.system.adapters.platform.in_memory_geocoder import InMemoryGeocoder
from app.modules.system.application.describe_place import (
    DescribePlace,
    DescribePlaceQuery,
)
from app.modules.system.application.look_up_places import (
    LookUpPlaces,
    LookUpPlacesQuery,
)
from app.modules.system.domain.places import (
    AddressLookupOffError,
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
