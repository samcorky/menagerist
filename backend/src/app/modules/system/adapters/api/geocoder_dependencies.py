"""The address lookup service, once an administrator has turned it on."""

from functools import lru_cache
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.system.adapters.platform.cached_geocoder import CachedGeocoder
from app.modules.system.adapters.platform.photon_geocoder import PhotonGeocoder
from app.modules.system.application.setting_keys import (
    ADDRESS_LOOKUP_ENABLED,
    ADDRESS_LOOKUP_URL,
)
from app.platform.outbound_http import outbound_http
from app.platform.short_lived_store import get_short_lived_store

if TYPE_CHECKING:
    from app.modules.system.ports.geocoder import Geocoder


@lru_cache(maxsize=4)
def _geocoder_for(url: str) -> Geocoder:
    """One per service, so its throttle and fallback are shared by every request."""
    return CachedGeocoder(
        PhotonGeocoder(outbound_http(), url), get_short_lived_store(), source=url
    )


async def get_geocoder() -> Geocoder | None:
    """The address lookup service, or None until an administrator turns it on."""
    settings = get_settings_reader()
    if not await settings.get(ADDRESS_LOOKUP_ENABLED):
        return None
    return _geocoder_for(await settings.get(ADDRESS_LOOKUP_URL))
