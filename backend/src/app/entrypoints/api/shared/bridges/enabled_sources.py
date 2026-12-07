"""Which outside sources are turned on, for searches about their pictures."""

from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_provider_registry,
    get_provider_settings,
)


async def enabled_source_keys() -> frozenset[str]:
    """Return the keys of the sources an administrator has turned on."""
    enabled = await get_provider_registry().enabled(get_provider_settings())
    return frozenset(provider.info.key for provider in enabled)
