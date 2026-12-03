"""List the instance settings administrators saved, and whether each is in force."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.settings.application.resolution import resolve_setting
from app.modules.settings.domain.setting import SettingScope, SettingValue
from app.modules.settings.ports.setting_value_repository import SettingValueRepository
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.settings.ports.settings_catalogue import SettingsCatalogue
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


class SavedSettingOutcome(StrEnum):
    """What became of a saved value."""

    APPLIED = "applied"
    # The deployment's environment sets this setting, so the saved value never applies.
    PINNED = "pinned"
    # The value no longer satisfies the setting's constraints; the default applies.
    INVALID = "invalid"


@dataclass(frozen=True, kw_only=True)
class SavedSetting:
    """One saved instance setting that differs from what the deployment would give."""

    key: str
    value: SettingValue
    outcome: SavedSettingOutcome
    env_name: str | None


@dataclass(frozen=True, kw_only=True)
class ListSavedSettingsQuery:
    """Takes no filter."""


class ListSavedSettings(
    QueryHandler[SettingValueRepository, ListSavedSettingsQuery, list[SavedSetting]]
):
    """The saved instance settings that change, or would change, what the server uses.

    A value equal to the default changes nothing and is left out, as is a row for a
    setting that no longer exists. Secrets are never tunable, so no value here is one.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self,
        repos: SettingValueRepository,
        guard: AccessGuard,
        catalogue: SettingsCatalogue,
    ) -> None:
        super().__init__(repos, guard)
        self._catalogue = catalogue

    async def _handle(
        self, request: ListSavedSettingsQuery, actor: Actor
    ) -> list[SavedSetting]:
        saved = await self._repos.list(SettingScope.INSTANCE, None)
        listed: list[SavedSetting] = []
        for descriptor in self._catalogue.descriptors(SettingScope.INSTANCE):
            row = saved.get(descriptor.key)
            if row is None:
                continue
            resolved = resolve_setting(self._catalogue, descriptor, row.value)
            if resolved.locked:
                outcome = SavedSettingOutcome.PINNED
            elif resolved.stored_invalid:
                outcome = SavedSettingOutcome.INVALID
            elif row.value == descriptor.default:
                continue
            else:
                outcome = SavedSettingOutcome.APPLIED
            listed.append(
                SavedSetting(
                    key=descriptor.key,
                    value=row.value,
                    outcome=outcome,
                    env_name=resolved.env_name,
                )
            )
        return listed
