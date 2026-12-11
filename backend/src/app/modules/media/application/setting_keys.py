"""The settings the media entrypoints read."""

from app.shared_kernel.settings import SettingKey

REMOVE_PHOTO_LOCATION = SettingKey[bool]("maps.remove_photo_location")
