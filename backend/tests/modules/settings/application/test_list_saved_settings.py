"""What administrators have saved, and whether each value is in force, for the logs."""

from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import uuid7

import pytest

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.settings.application.list_saved_settings import (
    ListSavedSettings,
    ListSavedSettingsQuery,
    SavedSetting,
    SavedSettingOutcome,
)
from app.modules.settings.domain.setting import StoredSetting
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
        InMemorySettingValueRepository,
    )
    from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
        PydanticSettingsCatalogue,
    )

type Stored = Callable[..., StoredSetting]


async def saved(
    repo: InMemorySettingValueRepository, catalogue: PydanticSettingsCatalogue
) -> list[SavedSetting]:
    """Ask as the system, as start-up does."""
    return await ListSavedSettings(repo, get_access_guard(), catalogue).handle(
        ListSavedSettingsQuery(), SYSTEM_ACTOR
    )


async def test_nothing_saved_lists_nothing(
    catalogue: PydanticSettingsCatalogue, repo: InMemorySettingValueRepository
) -> None:
    """An instance with nothing saved has nothing to report."""
    assert await saved(repo, catalogue) == []


async def test_a_saved_value_that_differs_applies(
    catalogue: PydanticSettingsCatalogue,
    repo: InMemorySettingValueRepository,
    make_stored: Stored,
) -> None:
    """A valid saved value other than the default is in force."""
    await repo.save(make_stored("backup.keep_last", 12))
    assert await saved(repo, catalogue) == [
        SavedSetting(
            key="backup.keep_last",
            value=12,
            outcome=SavedSettingOutcome.APPLIED,
            env_name="MENAGERIST_BACKUP_KEEP_LAST",
        )
    ]


async def test_a_saved_value_equal_to_the_default_changes_nothing(
    catalogue: PydanticSettingsCatalogue,
    repo: InMemorySettingValueRepository,
    make_stored: Stored,
) -> None:
    """Saving the default changes nothing, so it is left out."""
    await repo.save(make_stored("backup.keep_last", 7))
    assert await saved(repo, catalogue) == []


async def test_a_saved_value_for_a_pinned_setting_is_never_applied(
    pinned_catalogue: PydanticSettingsCatalogue,
    repo: InMemorySettingValueRepository,
    make_stored: Stored,
) -> None:
    """The deployment's pin wins over a saved value."""
    await repo.save(make_stored("backup.keep_last", 12))
    assert await saved(repo, pinned_catalogue) == [
        SavedSetting(
            key="backup.keep_last",
            value=12,
            outcome=SavedSettingOutcome.PINNED,
            env_name="MENAGERIST_BACKUP_KEEP_LAST",
        )
    ]


async def test_a_saved_value_that_no_longer_validates_is_ignored(
    catalogue: PydanticSettingsCatalogue,
    repo: InMemorySettingValueRepository,
    make_stored: Stored,
) -> None:
    """A value the setting no longer accepts gives way to the default."""
    await repo.save(make_stored("backup.keep_last", 0))
    [only] = await saved(repo, catalogue)
    assert (only.key, only.outcome) == ("backup.keep_last", SavedSettingOutcome.INVALID)


async def test_a_row_for_a_setting_that_no_longer_exists_is_left_out(
    catalogue: PydanticSettingsCatalogue,
    repo: InMemorySettingValueRepository,
    make_stored: Stored,
) -> None:
    """A row for a removed setting has no effect, so it is left out."""
    await repo.save(make_stored("backup.retired", "x"))
    assert await saved(repo, catalogue) == []


async def test_only_the_system_may_ask(
    catalogue: PydanticSettingsCatalogue, repo: InMemorySettingValueRepository
) -> None:
    """Only start-up asks; an administrator uses the settings page."""
    admin = Actor(id=uuid7(), roles=frozenset({"admin"}))
    with pytest.raises(ForbiddenError):
        await ListSavedSettings(repo, get_access_guard(), catalogue).handle(
            ListSavedSettingsQuery(), admin
        )
