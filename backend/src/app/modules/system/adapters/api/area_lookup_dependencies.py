"""The area lookup service, once an administrator has turned it on."""

from functools import lru_cache
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.system.adapters.platform.cached_area_lookup import CachedAreaLookup
from app.modules.system.adapters.platform.nominatim_area_lookup import (
    NominatimAreaLookup,
)
from app.modules.system.application.setting_keys import (
    AREA_LOOKUP_ENABLED,
    AREA_LOOKUP_URL,
)
from app.platform.outbound_http import outbound_http
from app.platform.short_lived_store import get_short_lived_store

if TYPE_CHECKING:
    from app.modules.system.ports.area_lookup import AreaLookup


@lru_cache(maxsize=4)
def _lookup_for(url: str) -> AreaLookup:
    """One per service, so its throttle and fallback are shared by every request."""
    return CachedAreaLookup(
        NominatimAreaLookup(outbound_http(), url),
        get_short_lived_store(),
        source=url,
    )


async def get_area_lookup() -> AreaLookup | None:
    """The area lookup service, or None until an administrator turns it on."""
    settings = get_settings_reader()
    if not await settings.get(AREA_LOOKUP_ENABLED):
        return None
    return _lookup_for(await settings.get(AREA_LOOKUP_URL))
