import pytest
from pydantic import ValidationError

from app.platform.config.maps import MapSettings


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "http://tiles.local:8080/styles/{z}/{x}/{y}@2x.png?key=abc",
    ],
)
def test_a_tile_address_is_taken(url: str) -> None:
    """A template with all three numbers, or nothing at all."""
    assert MapSettings(tile_url=url).tile_url == url


@pytest.mark.parametrize(
    "url",
    [
        "https://tiles.example.org/{z}/{x}.png",
        "ftp://tiles.example.org/{z}/{x}/{y}.png",
        "https://{s}.tiles.example.org/{z}/{x}/{y}.png",
        "https://user:secret@tiles.example.org/{z}/{x}/{y}.png",
        "https://tiles.example.org;script-src *//{z}/{x}/{y}.png",
        "/{z}/{x}/{y}.png",
    ],
)
def test_other_addresses_are_refused(url: str) -> None:
    """Anything that could not be fetched, or would widen the security policy."""
    with pytest.raises(ValidationError):
        MapSettings(tile_url=url)
