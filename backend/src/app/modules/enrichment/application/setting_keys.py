"""The tunable settings this module reads."""

from app.shared_kernel.settings import SettingKey

PROVIDER_GROUP_PREFIX = "enrichment_"


def provider_enabled_key(provider_key: str) -> SettingKey[bool]:
    """Return the key of a provider's `enabled` switch: `enrichment_<key>.enabled`."""
    return SettingKey[bool](f"{PROVIDER_GROUP_PREFIX}{provider_key}.enabled")
