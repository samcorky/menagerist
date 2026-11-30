"""The graph module's view of what other modules hold about an item type."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_enrichment_uow,
)
from app.modules.enrichment.application.purge_type_sources import (
    PurgeTypeSources,
    PurgeTypeSourcesCommand,
)
from app.platform.database import get_session_factory
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork


class TypeDependentsPurger:
    """Purges an item type's enrichment sources through the System use case."""

    def __init__(
        self, *, guard: AccessGuard, enrichment_uow: Callable[[], EnrichmentUnitOfWork]
    ) -> None:
        self._guard = guard
        self._enrichment_uow = enrichment_uow

    async def purge_for_type(self, type_id: uuid.UUID) -> None:
        """Delete the type's enrichment sources."""
        await PurgeTypeSources(self._enrichment_uow(), self._guard).handle(
            PurgeTypeSourcesCommand(type_id=type_id), SYSTEM_ACTOR
        )


def get_type_dependents(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> TypeDependentsPurger:
    """Return the purger over Postgres."""
    return TypeDependentsPurger(
        guard=guard,
        enrichment_uow=lambda: create_enrichment_uow(session_factory),
    )
