"""The lookup service is used only once it has been turned on."""

from typing import TYPE_CHECKING

import pytest

from app.modules.system.adapters.api import geocoder_dependencies
from app.modules.system.adapters.platform.cached_geocoder import CachedGeocoder
from app.modules.system.application.setting_keys import (
    ADDRESS_LOOKUP_ENABLED,
    ADDRESS_LOOKUP_URL,
)
from app.platform.config.maps import MapSettings

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey


@pytest.mark.parametrize("enabled", [False, True])
async def test_lookup_needs_turning_on(
    enabled: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The address is there from the start; the switch is what sends anything."""
    values = {
        ADDRESS_LOOKUP_ENABLED.key: enabled,
        ADDRESS_LOOKUP_URL.key: MapSettings().address_lookup_url,
    }

    class Reader:
        async def get(self, key: SettingKey[object]) -> object:
            return values[key.key]

    monkeypatch.setattr(geocoder_dependencies, "get_settings_reader", Reader)

    geocoder = await geocoder_dependencies.get_geocoder()

    assert isinstance(geocoder, CachedGeocoder) is enabled


def test_the_public_service_is_filled_in_and_off() -> None:
    """Nothing leaves the server by default."""
    settings = MapSettings()

    assert settings.address_lookup_enabled is False
    assert settings.address_lookup_url == "https://photon.komoot.io"
