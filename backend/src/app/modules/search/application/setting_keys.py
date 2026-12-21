"""The settings the search entrypoints read."""

from app.shared_kernel.settings import SettingKey

HIDE_EXAMPLES = SettingKey[bool]("search.hide_examples")
