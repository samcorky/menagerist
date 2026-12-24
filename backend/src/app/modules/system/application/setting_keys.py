"""The tunable settings this module reads."""

from app.shared_kernel.settings import SettingKey

RELEASE_CHANNEL = SettingKey[str]("release.channel")
BRANDING_NAME = SettingKey[str]("branding.name")
BRANDING_SHORT_NAME = SettingKey[str]("branding.short_name")
BRANDING_DESCRIPTION = SettingKey[str]("branding.description")
MAP_TILE_URL = SettingKey[str]("maps.tile_url")
MAP_TILE_ATTRIBUTION = SettingKey[str]("maps.tile_attribution")
MAP_TILE_MAX_ZOOM = SettingKey[int]("maps.tile_max_zoom")
ADDRESS_LOOKUP_ENABLED = SettingKey[bool]("maps.address_lookup_enabled")
ADDRESS_LOOKUP_URL = SettingKey[str]("maps.address_lookup_url")
AREA_LOOKUP_ENABLED = SettingKey[bool]("maps.area_lookup_enabled")
AREA_LOOKUP_URL = SettingKey[str]("maps.area_lookup_url")
MEDIA_MIN_FREE_SPACE = SettingKey[str]("media.min_free_space")
BACKUP_MIN_FREE_SPACE = SettingKey[str]("backup.min_free_space")
