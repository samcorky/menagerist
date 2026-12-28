"""The tunable settings this module reads."""

from app.shared_kernel.settings import SettingKey

PROVIDER_GROUP_PREFIX = "enrichment_"

# A person's own switch for the scheduled check of their linked items.
SCHEDULED_CHECK = SettingKey[bool]("enrichment.scheduled_check")
SCHEDULED_FILL = SettingKey[bool]("enrichment.scheduled_fill")


def provider_enabled_key(provider_key: str) -> SettingKey[bool]:
    """Return the key of a provider's `enabled` switch: `enrichment_<key>.enabled`."""
    return SettingKey[bool](f"{PROVIDER_GROUP_PREFIX}{provider_key}.enabled")


def provider_cache_ttl_key(provider_key: str) -> SettingKey[str]:
    """Return the key of a provider's cache lifetime: `enrichment_<key>.cache_ttl`."""
    return SettingKey[str](f"{PROVIDER_GROUP_PREFIX}{provider_key}.cache_ttl")


def provider_rate_key(provider_key: str) -> SettingKey[int]:
    """Return the key of a provider's rate: `enrichment_<key>.lookups_per_second`."""
    return SettingKey[int](f"{PROVIDER_GROUP_PREFIX}{provider_key}.lookups_per_second")


def provider_forget_key(provider_key: str) -> SettingKey[bool]:
    """Return the key of `enrichment_<key>.forget_on_upgrade`."""
    return SettingKey[bool](f"{PROVIDER_GROUP_PREFIX}{provider_key}.forget_on_upgrade")
