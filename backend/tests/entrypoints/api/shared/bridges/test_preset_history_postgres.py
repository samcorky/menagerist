"""A preset change and its history entry commit together, in one session."""

import uuid
from typing import TYPE_CHECKING

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.preset_history import build_preset_history
from app.modules.presets.adapters.persistence.unit_of_work import create_preset_uow
from app.modules.presets.application.create_preset import (
    CreatePreset,
    CreatePresetCommand,
)
from app.modules.presets.application.update_preset import (
    UpdatePreset,
    UpdatePresetCommand,
)
from app.modules.presets.domain.preset_history import PresetAction
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

OWNER = Actor(id=uuid.UUID(int=0xB3), roles=frozenset({"member"}))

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


async def test_changes_are_kept_with_the_preset_and_only_its_owner_reads_them(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Created and updated are in the history, newest first."""
    uow = create_preset_uow(session_factory, build_preset_history)
    guard = InMemoryAccessGuard()
    made = await CreatePreset(uow, guard).handle(
        CreatePresetCommand(
            kind="field", label="Condition", definition={"property": {"type": "string"}}
        ),
        OWNER,
    )
    await UpdatePreset(uow, guard).handle(
        UpdatePresetCommand(preset_id=made.id, label="Grade"), OWNER
    )

    async with session_factory() as session:
        history = build_preset_history(session)
        page = await history.page(
            made.id,
            scope=ContentFilter.of(OWNER.id),
            page=PageRequest(sort="created_at", order=SortOrder.DESC),
        )
        stranger = await history.page(
            made.id,
            scope=ContentFilter.of(uuid.UUID(int=0xB4)),
            page=PageRequest(sort="created_at", order=SortOrder.DESC),
        )
    assert [e.action for e in page.items] == [
        PresetAction.UPDATED,
        PresetAction.CREATED,
    ]
    assert stranger.items == []
