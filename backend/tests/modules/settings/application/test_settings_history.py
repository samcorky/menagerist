"""Changes to settings are recorded in the history, with the change."""

import uuid
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.settings.adapters.persistence.in_memory_settings_history import (
    InMemorySettingsHistory,
)
from app.modules.settings.adapters.persistence.unit_of_work import (
    create_in_memory_settings_uow,
)
from app.modules.settings.application.list_settings_history import (
    ListMySettingsHistory,
    ListSettingsHistory,
    ListSettingsHistoryQuery,
)
from app.modules.settings.application.reset_my_setting import (
    ResetMySetting,
    ResetMySettingCommand,
)
from app.modules.settings.application.reset_setting import (
    ResetSetting,
    ResetSettingCommand,
)
from app.modules.settings.application.update_my_settings import (
    UpdateMySettings,
    UpdateMySettingsCommand,
)
from app.modules.settings.application.update_settings import (
    UpdateSettings,
    UpdateSettingsCommand,
)
from app.modules.settings.domain.setting import SettingScope
from app.modules.settings.domain.settings_history import SettingsAction, SettingsCause
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor

if TYPE_CHECKING:
    from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
        InMemorySettingValueRepository,
    )
    from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
        PydanticSettingsCatalogue,
    )

ADMIN = Actor(id=uuid.UUID(int=0xA), roles=frozenset({"admin"}))
ALICE = Actor(id=uuid.UUID(int=0xB), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xC), roles=frozenset({"member"}))
GUARD = get_access_guard()


async def test_saving_and_resetting_instance_settings_are_recorded(
    repo: InMemorySettingValueRepository, catalogue: PydanticSettingsCatalogue
) -> None:
    """A new value has no old one; a change has both; a reset keeps what it removed."""
    history = InMemorySettingsHistory()
    uow = create_in_memory_settings_uow(repo, history)

    update = UpdateSettings(uow, GUARD, catalogue)
    await update.handle(UpdateSettingsCommand(values={"backup.keep_last": 3}), ADMIN)
    await update.handle(UpdateSettingsCommand(values={"backup.keep_last": 3}), ADMIN)
    await update.handle(UpdateSettingsCommand(values={"backup.keep_last": 5}), ADMIN)
    reset = ResetSetting(uow, GUARD, catalogue)
    await reset.handle(ResetSettingCommand(key="backup.keep_last"), ADMIN)
    await reset.handle(ResetSettingCommand(key="backup.keep_last"), ADMIN)

    assert [(c.action, c.changes) for c, _ in history.recorded] == [
        (SettingsAction.UPDATED, {"backup.keep_last": {"new": 3}}),
        (SettingsAction.UPDATED, {"backup.keep_last": {"old": 3, "new": 5}}),
        (SettingsAction.RESET, {"backup.keep_last": {"old": 5}}),
    ]
    assert {(c.scope, c.owner_id) for c, _ in history.recorded} == {
        (SettingScope.INSTANCE, None)
    }


async def test_the_system_saving_values_is_recorded_as_the_system(
    repo: InMemorySettingValueRepository, catalogue: PydanticSettingsCatalogue
) -> None:
    """Its cause says so, rather than a person's edit."""
    history = InMemorySettingsHistory()

    await UpdateSettings(
        create_in_memory_settings_uow(repo, history), GUARD, catalogue
    ).handle(UpdateSettingsCommand(values={"backup.keep_last": 3}), SYSTEM_ACTOR)

    assert [c.cause for c, _ in history.recorded] == [SettingsCause.SYSTEM]


async def test_a_persons_own_changes_are_owned_by_them(
    repo: InMemorySettingValueRepository, catalogue: PydanticSettingsCatalogue
) -> None:
    """Each person reads only their own."""
    history = InMemorySettingsHistory()
    uow = create_in_memory_settings_uow(repo, history)
    update = UpdateMySettings(uow, GUARD, catalogue)
    await update.handle(
        UpdateMySettingsCommand(values={"display.timezone": "Europe/Dublin"}), ALICE
    )
    await ResetMySetting(uow, GUARD, catalogue).handle(
        ResetMySettingCommand(key="display.timezone"), ALICE
    )
    await update.handle(
        UpdateMySettingsCommand(values={"display.timezone": "Asia/Tokyo"}), BOB
    )

    alice = await ListMySettingsHistory(history, GUARD).handle(
        ListSettingsHistoryQuery(), ALICE
    )
    bob = await ListMySettingsHistory(history, GUARD).handle(
        ListSettingsHistoryQuery(), BOB
    )
    administrators = await ListSettingsHistory(history, GUARD).handle(
        ListSettingsHistoryQuery(), ADMIN
    )

    assert [e.action for e in alice.items] == [
        SettingsAction.RESET,
        SettingsAction.UPDATED,
    ]
    assert [e.changes for e in bob.items] == [
        {"display.timezone": {"new": "Asia/Tokyo"}}
    ]
    assert administrators.items == []


async def test_without_a_history_nothing_is_recorded(
    repo: InMemorySettingValueRepository, catalogue: PydanticSettingsCatalogue
) -> None:
    """Settings alone keep none, and saving still works."""
    uow = create_in_memory_settings_uow(repo)

    saved = await UpdateSettings(uow, GUARD, catalogue).handle(
        UpdateSettingsCommand(values={"backup.keep_last": 3}), ADMIN
    )

    assert saved[0].value == 3
