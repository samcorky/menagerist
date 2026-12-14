"""Reading Photon's replies, and what happens when there is none."""

import json
from typing import Any

import pytest

from app.modules.system.adapters.platform.photon_geocoder import PhotonGeocoder
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    PlaceMatch,
)
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)

BASE = "https://photon.example"


def _feature(coordinates: object, **properties: object) -> dict[str, Any]:
    return {"geometry": {"coordinates": coordinates}, "properties": properties}


def _http(path: str, body: object, status: int = 200) -> InMemoryOutboundHttp:
    http = InMemoryOutboundHttp()
    url = f"{BASE}/{path}"
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    http.reply(url, OutboundResponse(url=url, status=status, body=content))
    return http


async def test_a_search_names_each_place_from_the_nearest_part_outwards() -> None:
    """Repeats are said once, and the question goes as the person typed it."""
    downing = _feature(
        [-0.1276965, 51.5034878],
        name="10 Downing Street",
        housenumber="10",
        street="Downing Street",
        city="London",
        state="England",
        postcode="SW1A 2AA",
        country="United Kingdom",
    )
    http = _http("api", {"features": [downing]})

    found = await PhotonGeocoder(http, f"{BASE}/").search("10 Downing Street")

    assert found == [
        PlaceMatch(
            lat=51.5034878,
            lon=-0.1276965,
            label="10 Downing Street, London, England, SW1A 2AA, United Kingdom",
            country="United Kingdom",
            region="England",
            city="London",
        )
    ]
    [asked] = http.requests
    assert asked.params == {"q": "10 Downing Street", "limit": 5, "lang": "en"}
    assert asked.admin_configured


async def test_an_address_leaves_out_what_trades_there() -> None:
    """The shop at a point is not its address, unless there is no street."""
    shop = _feature(
        [-5.05, 50.26], name="TUI", housenumber="6", street="Boscawen Street"
    )
    http = _http("reverse", {"features": [shop]})

    found = await PhotonGeocoder(http, BASE).reverse(50.26, -5.05)

    assert found == PlaceMatch(lat=50.26, lon=-5.05, label="6 Boscawen Street")
    assert http.requests[0].params["lat"] == "50.26"


async def test_a_place_with_no_street_keeps_its_name() -> None:
    """A peak or a lake is known by its name."""
    http = _http("reverse", {"features": [_feature([1, 2], name="Rough Tor")]})

    found = await PhotonGeocoder(http, BASE).reverse(2, 1)

    assert found == PlaceMatch(lat=2, lon=1, label="Rough Tor")


async def test_nothing_there_is_no_address() -> None:
    """At sea, say."""
    http = _http("reverse", {"features": []})

    assert await PhotonGeocoder(http, BASE).reverse(0, 0) is None


@pytest.mark.parametrize(
    "feature",
    [
        "odd",
        {"geometry": None, "properties": {}},
        _feature([1], name="x"),
        _feature([200, 0], name="x"),
        _feature(["1", "2"], name="x"),
        _feature([1, 2]),
    ],
)
async def test_a_feature_without_a_point_or_a_name_is_dropped(
    feature: object,
) -> None:
    """Only what a person can choose and a map can place."""
    http = _http("api", {"features": [feature]})

    assert await PhotonGeocoder(http, BASE).search("x") == []


@pytest.mark.parametrize(
    ("body", "status"),
    [({"features": "no"}, 200), (b"not json", 200), ({}, 500), ([], 200)],
)
async def test_an_unreadable_reply_is_unavailable(body: object, status: int) -> None:
    """One message for the person, whatever went wrong."""
    http = _http("api", body, status)

    with pytest.raises(AddressLookupUnavailableError):
        await PhotonGeocoder(http, BASE).search("x")


async def test_a_refused_address_is_unavailable() -> None:
    """Such as a private address nobody said to trust."""
    http = InMemoryOutboundHttp()
    http.reply(f"{BASE}/api", OutboundHttpError(OutboundFailure.BLOCKED_ADDRESS))

    with pytest.raises(AddressLookupUnavailableError):
        await PhotonGeocoder(http, BASE).search("x")


async def test_being_told_to_slow_down_is_busy() -> None:
    """So the person is asked to wait rather than told it is broken."""
    http = _http("api", {}, 429)

    with pytest.raises(AddressLookupBusyError):
        await PhotonGeocoder(http, BASE).search("x")


async def test_a_place_that_is_a_city_names_itself_as_the_city() -> None:
    """A search for a city gives no `city` beside it: the place is the city."""
    chicago = _feature(
        [-87.6, 41.9], name="Chicago", type="city", country="United States"
    )
    http = _http("api", {"features": [chicago]})

    [found] = await PhotonGeocoder(http, BASE).search("Chicago")

    assert (found.city, found.country, found.region) == (
        "Chicago",
        "United States",
        None,
    )
