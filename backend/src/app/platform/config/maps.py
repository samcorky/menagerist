from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Labels, Scope, Tunable


class MapSettings(MenageristBaseSettings, group="maps", label="Maps and places"):
    """How places open. People choose; the deployment sets the default."""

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


@lru_cache(maxsize=1)
def get_map_settings() -> MapSettings:
    """Return the cached map settings."""
    return MapSettings()
