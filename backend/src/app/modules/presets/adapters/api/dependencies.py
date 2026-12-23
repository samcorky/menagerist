from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.preset_history import build_preset_history
from app.entrypoints.api.shared.bridges.preset_usage import (
    GraphPresetUsage,
    get_preset_usage,
)
from app.modules.presets.adapters.persistence.unit_of_work import (
    build_preset_repos,
    create_preset_uow,
)
from app.modules.presets.application.create_preset import CreatePreset
from app.modules.presets.application.delete_preset import DeletePreset
from app.modules.presets.application.get_preset import GetPreset
from app.modules.presets.application.list_preset_history import ListPresetHistory
from app.modules.presets.application.list_presets import ListPresets
from app.modules.presets.application.undo_preset_change import UndoPresetChange
from app.modules.presets.application.update_preset import UpdatePreset
from app.modules.presets.ports.unit_of_work import PresetRepos, PresetUnitOfWork
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.shared_kernel.access_guard import AccessGuard


def get_preset_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> PresetUnitOfWork:
    """Return a unit of work over the preset table, for commands."""
    return create_preset_uow(session_factory, build_preset_history)


async def get_preset_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[PresetRepos]:
    """Return a read-only repository bundle over the preset table, for queries."""
    async with session_factory() as session:
        repos = build_preset_repos(session)
        repos.history = build_preset_history(session)
        yield repos


def get_create_preset_use_case(
    uow: Annotated[PresetUnitOfWork, Depends(get_preset_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CreatePreset:
    return CreatePreset(uow, guard)


def get_list_preset_history_use_case(
    repos: Annotated[PresetRepos, Depends(get_preset_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListPresetHistory:
    return ListPresetHistory(repos, guard)


def get_undo_preset_change_use_case(
    uow: Annotated[PresetUnitOfWork, Depends(get_preset_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    update: Annotated[UpdatePreset, Depends(get_update_preset_use_case)],
) -> UndoPresetChange:
    return UndoPresetChange(uow, guard, update)


def get_get_preset_use_case(
    repos: Annotated[PresetRepos, Depends(get_preset_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetPreset:
    return GetPreset(repos, guard)


def get_list_presets_use_case(
    repos: Annotated[PresetRepos, Depends(get_preset_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListPresets:
    return ListPresets(repos, guard)


def get_update_preset_use_case(
    uow: Annotated[PresetUnitOfWork, Depends(get_preset_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdatePreset:
    return UpdatePreset(uow, guard)


def get_delete_preset_use_case(
    uow: Annotated[PresetUnitOfWork, Depends(get_preset_uow)],
    usage: Annotated[GraphPresetUsage, Depends(get_preset_usage)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeletePreset:
    return DeletePreset(uow, guard, usage)
