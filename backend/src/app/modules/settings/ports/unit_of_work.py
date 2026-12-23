"""The settings repository bundle and its transaction boundary."""

from dataclasses import dataclass

from app.modules.settings.ports.setting_value_repository import SettingValueRepository
from app.modules.settings.ports.settings_history import SettingsHistory
from app.shared_kernel.unit_of_work import UnitOfWork


@dataclass(kw_only=True)
class SettingsRepos:
    """Repositories participating in one settings transaction."""

    values: SettingValueRepository
    # Records changes in the shared history; none where there is no graph.
    history: SettingsHistory | None = None


SettingsUnitOfWork = UnitOfWork[SettingsRepos]
