from typing import TYPE_CHECKING

from app.modules.enrichment.application.setting_keys import provider_enabled_key

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingsReader


class ReaderProviderSettings:
    """`ProviderSettings` read from each provider's own settings group."""

    def __init__(self, reader: SettingsReader) -> None:
        """Initialise with the settings reader."""
        self._reader = reader

    async def is_enabled(self, provider_key: str) -> bool:
        """Return the provider's `enrichment_<key>.enabled` setting."""
        return await self._reader.get(provider_enabled_key(provider_key))
