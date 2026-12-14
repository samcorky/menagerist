import re
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Labels, Scope, Tunable

# The host goes into the page's security policy, so only a plain host and port pass.
_TILE_ADDRESS = re.compile(r"https?://[A-Za-z0-9.-]+(:\d+)?/\S*")


def _tile_template(value: str) -> str:
    if value and not (
        _TILE_ADDRESS.fullmatch(value)
        and all(part in value for part in ("{z}", "{x}", "{y}"))
    ):
        msg = (
            "give an address such as https://tiles.example.org/{z}/{x}/{y}.png, "
            + "with {z}, {x} and {y} where the tile numbers go"
        )
        raise ValueError(msg)
    return value


_SERVICE_ADDRESS = re.compile(r"https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?")


def _service_address(value: str) -> str:
    if not _SERVICE_ADDRESS.fullmatch(value):
        msg = "give an address such as https://photon.komoot.io"
        raise ValueError(msg)
    return value


class MapSettings(MenageristBaseSettings, group="maps", label="Maps and places"):
    """Where maps come from, and how places are shown to each person."""

    tile_url: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=500),
        AfterValidator(_tile_template),
        Field(
            title="Map tile address",
            description=(
                "Where map pictures come from, as an address with {z}, {x} and "
                + "{y} in it. Empty shows no maps. Browsers fetch tiles directly, so "
                + "the provider sees each viewer's IP address, can tell where the "
                + "places on their maps are, and sees any key here. The default is "
                + "OpenStreetMap's own server, which guarantees nothing and forbids "
                + "bulk or offline fetching: https://operations.osmfoundation.org/policies/tiles/"
            ),
        ),
        Tunable(),
    ] = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    tile_attribution: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=200),
        Field(
            title="Map credit",
            description="Shown on every map, as the tile provider asks.",
        ),
        Tunable(),
    ] = "© OpenStreetMap contributors"
    tile_max_zoom: Annotated[
        int,
        Field(
            title="Closest map zoom",
            description="The highest zoom level the tile provider serves.",
            ge=1,
            le=22,
        ),
        Tunable(),
    ] = 19

    address_lookup_enabled: Annotated[
        bool,
        Field(
            title="Address lookup",
            description=(
                "Lets people find a place by name or address, and the address of a "
                + "position. What they look up, typed words or a position, is sent "
                + "from this server to the lookup service."
            ),
        ),
        Tunable(),
    ] = False
    address_lookup_url: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=500),
        AfterValidator(_service_address),
        Field(
            title="Address lookup service",
            description=(
                "The address of the Photon service that lookups are sent to. The "
                + "public one, filled in here, is for light use and guarantees "
                + "nothing; heavier users should run their own."
            ),
        ),
        Tunable(),
    ] = "https://photon.komoot.io"

    area_lookup_enabled: Annotated[
        bool,
        Field(
            title="Area lookup",
            description=(
                "Lets people find the outline of a place by name, such as a town or "
                + "a forest, to search inside it, and keeps the outline of a place "
                + "they pick or fill in from a source, to draw on its map. The "
                + "place's name is sent from this server to the lookup service."
            ),
        ),
        Tunable(),
    ] = False
    area_lookup_url: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=500),
        AfterValidator(_service_address),
        Field(
            title="Area lookup service",
            description=(
                "The address of the Nominatim service that area names are sent to. "
                + "The public one, filled in here, is run by OpenStreetMap for light "
                + "use, guarantees nothing and may withdraw access. Using it means "
                + "following its policy: "
                + "https://operations.osmfoundation.org/policies/nominatim/"
            ),
        ),
        Tunable(),
    ] = "https://nominatim.openstreetmap.org"

    distance_units: Annotated[
        Literal["kilometres", "miles"],
        Labels({"kilometres": "Kilometres", "miles": "Miles"}),
        Field(title="Distances in", description="The scale shown on maps."),
        Tunable(scope=Scope.USER),
    ] = "kilometres"

    map_app: Annotated[
        Literal["openstreetmap", "google", "apple", "device"],
        Labels(
            {
                "openstreetmap": "OpenStreetMap",
                "google": "Google Maps",
                "apple": "Apple Maps",
                "device": "My device's map app",
            }
        ),
        Field(
            title="Open places in",
            description=(
                "Where 'Open in maps' goes. Nothing is sent until you follow the "
                + "link. A device's map app is mostly found on phones."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = "openstreetmap"

    remove_photo_location: Annotated[
        bool,
        Field(
            title="Remove location from photos you add",
            description=(
                "Takes the GPS position out of a photo as it is uploaded. It cannot "
                + "be put back. Photos you already have are left as they are."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = False


@lru_cache(maxsize=1)
def get_map_settings() -> MapSettings:
    """Return the cached map settings."""
    return MapSettings()
