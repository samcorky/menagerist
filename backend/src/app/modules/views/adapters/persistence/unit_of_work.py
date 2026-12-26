from typing import TYPE_CHECKING

from app.modules.views.adapters.persistence.view_repository import (
    SqlAlchemyViewRepository,
)
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.platform.unit_of_work import SqlAlchemySessionUnitOfWork
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.views.ports.unit_of_work import ViewsUnitOfWork


def build_views_repos(session: AsyncSession) -> ViewsRepos:
    """Build a `ViewsRepos` bundle of SQLAlchemy repositories over `session`."""
    return ViewsRepos(views=SqlAlchemyViewRepository(session))


def create_views_uow(
    session_factory: async_sessionmaker[AsyncSession],
) -> ViewsUnitOfWork:
    """Wrap a session factory in a SqlAlchemySessionUnitOfWork."""
    return SqlAlchemySessionUnitOfWork(session_factory, build_views_repos)


def create_in_memory_views_uow(repos: ViewsRepos) -> ViewsUnitOfWork:
    """Wrap repos in an InMemoryUnitOfWork."""
    return InMemoryUnitOfWork(repos)
