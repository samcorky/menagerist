"""An import finds the places its addresses name through the address lookup service."""

import pytest

from app.entrypoints.api.shared.bridges import transfer_places
from app.entrypoints.api.shared.bridges.transfer_places import (
    GeocodedPlaces,
    get_place_lookup,
)
from app.modules.system.adapters.platform.in_memory_geocoder import InMemoryGeocoder
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    PlaceMatch,
)
from app.modules.transfer.domain.errors import (
    InvalidImportFileError,
    PlaceLookupUnavailableError,
)
from app.modules.transfer.ports.place_lookup import FoundPlace


def _serve(monkeypatch: pytest.MonkeyPatch, geocoder: object) -> None:
    async def get_geocoder() -> object:
        return geocoder

    monkeypatch.setattr(transfer_places, "get_geocoder", get_geocoder)


async def test_the_best_match_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    """It is the first of what the service gives."""
    _serve(
        monkeypatch,
        InMemoryGeocoder([PlaceMatch(lat=51.5, lon=-0.1, label="London")]),
    )

    found = await get_place_lookup().find("london")

    assert found == FoundPlace(lat=51.5, lon=-0.1, label="London")


async def test_no_match_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """The row is for the import to report."""
    _serve(monkeypatch, InMemoryGeocoder())

    assert await GeocodedPlaces().find("nowhere") is None


async def test_it_says_when_the_service_is_not_set_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An administrator has not turned it on."""
    _serve(monkeypatch, None)

    with pytest.raises(InvalidImportFileError, match="not set up"):
        await GeocodedPlaces().find("London")


@pytest.mark.parametrize(
    "error", [AddressLookupBusyError("slow"), AddressLookupUnavailableError("down")]
)
async def test_a_service_that_cannot_answer_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Busy and down are the same to an import: try again later."""

    class Failing:
        async def search(self, text: str) -> list[PlaceMatch]:
            raise error

    _serve(monkeypatch, Failing())

    with pytest.raises(PlaceLookupUnavailableError, match="just now"):
        await GeocodedPlaces().find("London")
