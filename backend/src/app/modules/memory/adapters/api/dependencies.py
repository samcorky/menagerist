"""Wire the memory use cases to the database."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.memory.adapters.persistence.unit_of_work import (
    build_memory_repos,
    create_memory_uow,
)
from app.modules.memory.application.get_my_memory import GetMyMemory
from app.modules.memory.application.sync_memory_list import SyncMemoryList
from app.modules.memory.ports.memory_repository import MemoryRepository
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.shared_kernel.access_guard import AccessGuard


async def get_memory_entries(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[MemoryRepository]:
    """Return a read-only repository over the entries, for queries."""
    async with session_factory() as session:
        yield build_memory_repos(session).entries


def get_get_my_memory_use_case(
    entries: Annotated[MemoryRepository, Depends(get_memory_entries)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetMyMemory:
    return GetMyMemory(entries, guard)


def get_sync_memory_list_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> SyncMemoryList:
    return SyncMemoryList(create_memory_uow(session_factory), guard)
