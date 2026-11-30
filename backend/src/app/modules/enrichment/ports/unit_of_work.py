from dataclasses import dataclass

from app.modules.enrichment.ports.enrichment_link_repository import (
    EnrichmentLinkRepository,
)
from app.modules.enrichment.ports.type_source_repository import TypeSourceRepository
from app.shared_kernel.unit_of_work import UnitOfWork


@dataclass(kw_only=True)
class EnrichmentRepos:
    """The enrichment module repository bundle."""

    links: EnrichmentLinkRepository
    type_sources: TypeSourceRepository


EnrichmentUnitOfWork = UnitOfWork[EnrichmentRepos]
