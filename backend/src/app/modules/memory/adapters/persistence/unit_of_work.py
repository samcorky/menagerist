"""Compose SQLAlchemy and in-memory adapters using the shared units of work."""

from typing import TYPE_CHECKING

from app.modules.memory.adapters.persistence.in_memory_memory_repository import (
    InMemoryMemoryRepository,
)
from app.modules.memory.adapters.persistence.memory_repository import (
    SqlAlchemyMemoryRepository,
)
from app.modules.memory.ports.unit_of_work import MemoryRepos
from app.platform.unit_of_work import SqlAlchemySessionUnitOfWork
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.memory.ports.unit_of_work import MemoryUnitOfWork


def build_memory_repos(session: AsyncSession) -> MemoryRepos:
    """Bind the durable memory port to the caller's existing transaction."""
    return MemoryRepos(entries=SqlAlchemyMemoryRepository(session))


def create_memory_uow(
    session_factory: async_sessionmaker[AsyncSession],
) -> MemoryUnitOfWork:
    """Use the common SQLAlchemy unit of work."""
    return SqlAlchemySessionUnitOfWork(session_factory, build_memory_repos)


def create_in_memory_memory_uow(
    repo: InMemoryMemoryRepository | None = None,
) -> InMemoryUnitOfWork[MemoryRepos]:
    """Use the standard in-memory transaction signal implementation."""
    return InMemoryUnitOfWork(MemoryRepos(entries=repo or InMemoryMemoryRepository()))
