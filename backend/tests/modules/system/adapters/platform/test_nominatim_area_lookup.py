"""Reading Nominatim's replies, and what happens when there is none."""

import json

import pytest

from app.modules.system.adapters.platform.nominatim_area_lookup import (
    NominatimAreaLookup,
)
from app.modules.system.domain.places import (
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    AreaMatch,
)
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)
from app.shared_kernel.outline import MAX_OUTLINE_POINTS

BASE = "https://nominatim.example"
RING = [[0, 0], [1, 0], [1, 1], [0, 0]]
CLOSED = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0))


def _found(
    kind: str, coordinates: object, name: object = "A place"
) -> dict[str, object]:
    return {"display_name": name, "geojson": {"type": kind, "coordinates": coordinates}}


def _http(body: object, status: int = 200) -> InMemoryOutboundHttp:
    http = InMemoryOutboundHttp()
    url = f"{BASE}/search"
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    http.reply(url, OutboundResponse(url=url, status=status, body=content))
    return http


async def test_outlines_are_read_as_polygons() -> None:
    """A hole stays with its polygon, and separate parts stay apart."""
    http = _http(
        [
            _found("Polygon", [RING, RING], "With a hole"),
            _found("MultiPolygon", [[RING], [RING]], "In two parts"),
        ]
    )

    found = await NominatimAreaLookup(http, f"{BASE}/").search("New Forest")

    assert found == [
        AreaMatch(label="With a hole", outline=((CLOSED, CLOSED),)),
        AreaMatch(label="In two parts", outline=((CLOSED,), (CLOSED,))),
    ]
    [asked] = http.requests
    assert asked.params == {
        "q": "New Forest",
        "format": "jsonv2",
        "limit": 5,
        "polygon_geojson": 1,
        "polygon_threshold": "0.001",
        "accept-language": "en",
    }
    assert asked.admin_configured


@pytest.mark.parametrize(
    "result",
    [
        _found("Point", [0, 0]),
        _found("LineString", RING),
        _found("Polygon", None),
        _found("MultiPolygon", None),
        _found("MultiPolygon", [None]),
        _found("MultiPolygon", [[RING], []]),
        _found("Polygon", [[[0, 0], [1, 1], [0, 0]]]),
        _found("Polygon", [[[0, 0], [181, 0], [1, 1], [0, 0]]]),
        _found("Polygon", [[[0, 0], "x", [1, 1], [0, 0]]]),
        _found("Polygon", [[[0, 0]] * (MAX_OUTLINE_POINTS + 1)]),
        _found("Polygon", [RING], name="  "),
        _found("Polygon", [RING], name=7),
        {"display_name": "No shape"},
        "not a result",
    ],
)
async def test_what_has_no_usable_outline_is_left_out(result: object) -> None:
    """A point or a road is not an area."""
    http = _http([result])

    assert await NominatimAreaLookup(http, BASE).search("x") == []


@pytest.mark.parametrize(
    ("body", "status"), [(b"nope", 200), ({"error": "x"}, 200), ([], 500)]
)
async def test_a_reply_that_cannot_be_read_is_unavailable(
    body: object, status: int
) -> None:
    """Said the same way whatever went wrong."""
    with pytest.raises(AddressLookupUnavailableError):
        await NominatimAreaLookup(_http(body, status), BASE).search("x")


async def test_no_answer_is_unavailable() -> None:
    """A service that cannot be reached."""
    http = InMemoryOutboundHttp()
    http.reply(f"{BASE}/search", OutboundHttpError(OutboundFailure.TIMEOUT))

    with pytest.raises(AddressLookupUnavailableError):
        await NominatimAreaLookup(http, BASE).search("x")


async def test_being_asked_to_wait_is_passed_on() -> None:
    """With how long, when the service says."""
    with pytest.raises(AddressLookupBusyError):
        await NominatimAreaLookup(_http([], 429), BASE).search("x")
