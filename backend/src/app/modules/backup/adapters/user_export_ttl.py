"""How long a person's data export is kept, read from the settings."""

from typing import TYPE_CHECKING

from app.modules.backup.application.setting_keys import USER_EXPORT_TTL
from app.platform.units import duration_of

if TYPE_CHECKING:
    from datetime import timedelta

    from app.shared_kernel.settings import SettingsReader


async def user_export_ttl(reader: SettingsReader) -> timedelta:
    """The data export lifetime setting, as a time."""
    return duration_of(await reader.get(USER_EXPORT_TTL))
