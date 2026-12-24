from typing import TYPE_CHECKING

from app.modules.enrichment.adapters.persistence.collection_finding_repository import (
    SqlAlchemyCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.enrichment_link_repository import (
    SqlAlchemyEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.enrichment_run_repository import (
    SqlAlchemyEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.rejected_match_repository import (
    SqlAlchemyRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.type_source_repository import (
    SqlAlchemyTypeSourceRepository,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.platform.unit_of_work import SqlAlchemySessionUnitOfWork
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.enrichment.ports.link_history import LinkHistory
    from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork


def build_enrichment_repos(session: AsyncSession) -> EnrichmentRepos:
    """Build an `EnrichmentRepos` bundle of SQLAlchemy repositories over `session`."""
    return EnrichmentRepos(
        links=SqlAlchemyEnrichmentLinkRepository(session),
        type_sources=SqlAlchemyTypeSourceRepository(session),
        runs=SqlAlchemyEnrichmentRunRepository(session),
        rejections=SqlAlchemyRejectedMatchRepository(session),
        findings=SqlAlchemyCollectionFindingRepository(session),
    )


def create_enrichment_uow(
    session_factory: async_sessionmaker[AsyncSession],
    history: Callable[[AsyncSession], LinkHistory] | None = None,
) -> EnrichmentUnitOfWork:
    """Wrap a session factory in a SqlAlchemySessionUnitOfWork.

    `history` builds the recorder of changes to an item's links over the session the
    change uses, so an entry commits with it; enrichment alone keeps none.
    """
    if history is None:
        return SqlAlchemySessionUnitOfWork(session_factory, build_enrichment_repos)

    def build(session: AsyncSession) -> EnrichmentRepos:
        repos = build_enrichment_repos(session)
        repos.history = history(session)
        return repos

    return SqlAlchemySessionUnitOfWork(session_factory, build)


def create_in_memory_enrichment_uow(repos: EnrichmentRepos) -> EnrichmentUnitOfWork:
    """Wrap repos in an InMemoryUnitOfWork."""
    return InMemoryUnitOfWork(repos)
