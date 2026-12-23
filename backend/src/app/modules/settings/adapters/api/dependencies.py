"""Wire the settings use cases to the database and the deployment's settings."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.settings_history import build_settings_history
from app.entrypoints.api.shared.settings_reader import get_settings_catalogue
from app.modules.settings.adapters.persistence.unit_of_work import (
    build_settings_repos,
    create_settings_uow,
)
from app.modules.settings.application.get_my_settings_schema import GetMySettingsSchema
from app.modules.settings.application.get_settings_schema import GetSettingsSchema
from app.modules.settings.application.list_my_settings import ListMySettings
from app.modules.settings.application.list_settings import ListSettings
from app.modules.settings.application.list_settings_history import (
    ListMySettingsHistory,
    ListSettingsHistory,
)
from app.modules.settings.application.reset_my_setting import ResetMySetting
from app.modules.settings.application.reset_setting import ResetSetting
from app.modules.settings.application.update_my_settings import UpdateMySettings
from app.modules.settings.application.update_settings import UpdateSettings
from app.modules.settings.ports.setting_value_repository import SettingValueRepository
from app.modules.settings.ports.settings_catalogue import SettingsCatalogue
from app.modules.settings.ports.settings_history import SettingsHistory
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.shared_kernel.access_guard import AccessGuard


async def get_setting_values(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[SettingValueRepository]:
    """Return a read-only repository over the saved values, for queries."""
    async with session_factory() as session:
        yield build_settings_repos(session).values


def get_list_settings_use_case(
    values: Annotated[SettingValueRepository, Depends(get_setting_values)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> ListSettings:
    return ListSettings(values, guard, catalogue)


def get_get_settings_schema_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> GetSettingsSchema:
    return GetSettingsSchema(catalogue, guard)


def get_update_settings_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> UpdateSettings:
    return UpdateSettings(
        create_settings_uow(session_factory, build_settings_history), guard, catalogue
    )


def get_reset_setting_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> ResetSetting:
    return ResetSetting(
        create_settings_uow(session_factory, build_settings_history), guard, catalogue
    )


def get_list_my_settings_use_case(
    values: Annotated[SettingValueRepository, Depends(get_setting_values)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> ListMySettings:
    return ListMySettings(values, guard, catalogue)


def get_get_my_settings_schema_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> GetMySettingsSchema:
    return GetMySettingsSchema(catalogue, guard)


def get_update_my_settings_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> UpdateMySettings:
    return UpdateMySettings(
        create_settings_uow(session_factory, build_settings_history), guard, catalogue
    )


def get_reset_my_setting_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[SettingsCatalogue, Depends(get_settings_catalogue)],
) -> ResetMySetting:
    return ResetMySetting(
        create_settings_uow(session_factory, build_settings_history), guard, catalogue
    )


async def get_settings_history(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[SettingsHistory]:
    """Return a read-only reader of the settings history, for queries."""
    async with session_factory() as session:
        yield build_settings_history(session)


def get_list_settings_history_use_case(
    history: Annotated[SettingsHistory, Depends(get_settings_history)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListSettingsHistory:
    return ListSettingsHistory(history, guard)


def get_list_my_settings_history_use_case(
    history: Annotated[SettingsHistory, Depends(get_settings_history)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListMySettingsHistory:
    return ListMySettingsHistory(history, guard)
