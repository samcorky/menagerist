from dataclasses import dataclass

from app.modules.enrichment.ports.collection_finding_repository import (
    CollectionFindingRepository,
)
from app.modules.enrichment.ports.enrichment_link_repository import (
    EnrichmentLinkRepository,
)
from app.modules.enrichment.ports.enrichment_run_repository import (
    EnrichmentRunRepository,
)
from app.modules.enrichment.ports.link_history import LinkHistory
from app.modules.enrichment.ports.rejected_match_repository import (
    RejectedMatchRepository,
)
from app.modules.enrichment.ports.type_source_repository import TypeSourceRepository
from app.shared_kernel.unit_of_work import UnitOfWork


@dataclass(kw_only=True)
class EnrichmentRepos:
    """The enrichment module repository bundle."""

    links: EnrichmentLinkRepository
    type_sources: TypeSourceRepository
    runs: EnrichmentRunRepository
    rejections: RejectedMatchRepository
    findings: CollectionFindingRepository
    # Records changes to an item's links in its history; none where there is no graph.
    history: LinkHistory | None = None


EnrichmentUnitOfWork = UnitOfWork[EnrichmentRepos]
