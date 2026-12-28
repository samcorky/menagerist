"""Forget what sources gave that their terms no longer let be kept."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class ForgetExpiredRecordsCommand:
    """Request to forget kept records past their sources' limits."""


class ForgetExpiredRecords(
    CommandHandler[EnrichmentUnitOfWork, ForgetExpiredRecordsCommand, int]
):
    """Forget, on everyone's links, records a source's terms no longer let be kept.

    A source that may not be kept at all loses every record kept from it; one with a
    limit (TMDB's six months) loses those read longer ago than that. Returns how many
    links forgot theirs.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, registry: ProviderRegistry
    ) -> None:
        """Initialise with the providers, whose terms say what may be kept."""
        super().__init__(uow, guard)
        self._registry = registry

    async def _handle(self, command: ForgetExpiredRecordsCommand, actor: Actor) -> int:
        """Forget them source by source and commit."""
        now = datetime.now(UTC)
        gone = 0
        async with self._uow as repos:
            for provider in self._registry.all():
                info = provider.info
                if not info.storage_allowed:
                    before = now
                elif info.keep_values_for is not None:
                    before = now - info.keep_values_for
                else:
                    continue
                gone += await repos.links.forget_kept_before(info.key, before)
            await self._uow.commit()
        if gone:
            logger.info("expired source records forgotten", links=gone)
        return gone
