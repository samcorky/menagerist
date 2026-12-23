from typing import TYPE_CHECKING

from app.modules.presets.adapters.persistence.preset_repository import (
    SqlAlchemyPresetRepository,
)
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.platform.unit_of_work import SqlAlchemySessionUnitOfWork
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.presets.ports.preset_history import PresetHistory
    from app.modules.presets.ports.unit_of_work import PresetUnitOfWork


def build_preset_repos(session: AsyncSession) -> PresetRepos:
    """Build a `PresetRepos` bundle of SQLAlchemy repositories over `session`."""
    return PresetRepos(presets=SqlAlchemyPresetRepository(session))


def create_preset_uow(
    session_factory: async_sessionmaker[AsyncSession],
    history: Callable[[AsyncSession], PresetHistory] | None = None,
) -> PresetUnitOfWork:
    """Wrap a session factory in a SqlAlchemySessionUnitOfWork.

    `history` builds the recorder over the session the change uses, so an entry
    commits with it; presets alone keep none.
    """
    if history is None:
        return SqlAlchemySessionUnitOfWork(session_factory, build_preset_repos)

    def build(session: AsyncSession) -> PresetRepos:
        repos = build_preset_repos(session)
        repos.history = history(session)
        return repos

    return SqlAlchemySessionUnitOfWork(session_factory, build)


def create_in_memory_preset_uow(repos: PresetRepos) -> PresetUnitOfWork:
    """Wrap repos in an InMemoryUnitOfWork."""
    return InMemoryUnitOfWork(repos)
