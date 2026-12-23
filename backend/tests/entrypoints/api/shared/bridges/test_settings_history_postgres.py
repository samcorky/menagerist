"""A settings change and its history entry commit together, in one session."""

import uuid
from typing import TYPE_CHECKING

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.settings_history import build_settings_history
from app.modules.settings.adapters.persistence.unit_of_work import create_settings_uow
from app.modules.settings.adapters.platform.deployment_catalogue import build_catalogue
from app.modules.settings.application.update_my_settings import (
    UpdateMySettings,
    UpdateMySettingsCommand,
)
from app.modules.settings.application.update_settings import (
    UpdateSettings,
    UpdateSettingsCommand,
)
from app.modules.settings.domain.setting import SettingScope
from app.platform.config import BackupSettings, DateTimeSettings
from app.platform.config._discovery import discover
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

ADMIN = Actor(id=uuid.UUID(int=0xB1), roles=frozenset({"admin"}))
ALICE = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))

pytestmark = pytest.mark.integration


@pytest.fixture
async def session_factory(
    postgres_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions on one connection whose outer transaction is rolled back."""
    engine = create_async_engine(postgres_url)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        yield async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        await transaction.rollback()
    await engine.dispose()


async def test_changes_are_kept_with_the_values_and_read_by_their_owner(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The instance's entries have no owner; a person's are theirs alone."""
    catalogue = build_catalogue(
        discover([BackupSettings, DateTimeSettings]),
        {BackupSettings: BackupSettings(), DateTimeSettings: DateTimeSettings()},
    )
    guard = get_access_guard()
    uow = create_settings_uow(session_factory, build_settings_history)
    await UpdateSettings(uow, guard, catalogue).handle(
        UpdateSettingsCommand(values={"backup.keep_last": 3}), ADMIN
    )
    await UpdateMySettings(uow, guard, catalogue).handle(
        UpdateMySettingsCommand(values={"datetime.first_day": "monday"}), ALICE
    )
    newest = PageRequest(sort="created_at", order=SortOrder.DESC)

    async with session_factory() as session:
        history = build_settings_history(session)
        instance = await history.page(
            SettingScope.INSTANCE,
            None,
            content=ContentFilter.everyone(),
            page=newest,
        )
        own = await history.page(
            SettingScope.USER,
            ALICE.id,
            content=ContentFilter.of(ALICE.id),
            page=newest,
        )
        other = await history.page(
            SettingScope.USER,
            ALICE.id,
            content=ContentFilter.of(ADMIN.id),
            page=newest,
        )

    assert [e.changes for e in instance.items] == [{"backup.keep_last": {"new": 3}}]
    assert [e.changes for e in own.items] == [{"datetime.first_day": {"new": "monday"}}]
    assert other.items == []
