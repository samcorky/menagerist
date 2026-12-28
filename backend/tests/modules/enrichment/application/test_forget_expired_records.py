"""ForgetExpiredRecords: what a source's terms no longer let be kept is forgotten."""

import uuid
from datetime import UTC, datetime, timedelta

import time_machine

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.forget_expired_records import (
    ForgetExpiredRecords,
    ForgetExpiredRecordsCommand,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

NOW = datetime(2026, 12, 28, tzinfo=UTC)
OWNER = uuid.uuid4()
KINDS = (RecordKind(key="movie", label="Films"),)


def _source(key: str, **terms: object) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(key=key, label=key, kinds=KINDS, **terms)  # type: ignore[arg-type]
    return InMemoryEnrichmentProvider(info, {})


async def _linked(
    repos: EnrichmentRepos, provider: str, read: datetime
) -> EnrichmentLink:
    link = EnrichmentLink.create(OWNER, uuid.uuid4(), provider, "movie", "1", {})
    link.keep(EnrichedRecord(external_id="1", kind="movie", fields={}, read_at=read))
    await repos.links.add(link)
    return link


def test_forgetting_runs_for_the_system_alone() -> None:
    """It works across everyone's links, so no person runs it."""
    assert ForgetExpiredRecords.access == System()


async def test_records_past_a_source_s_limit_or_not_allowed_at_all_are_forgotten() -> (
    None
):
    """Newer ones, and sources with no limit, are left as they are."""
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    limited_old = await _linked(repos, "limited", NOW - timedelta(days=200))
    limited_new = await _linked(repos, "limited", NOW - timedelta(days=10))
    forbidden = await _linked(repos, "forbidden", NOW - timedelta(days=1))
    free = await _linked(repos, "free", NOW - timedelta(days=900))
    use_case = ForgetExpiredRecords(
        create_in_memory_enrichment_uow(repos),
        InMemoryAccessGuard(),
        ProviderRegistry(
            [
                _source("limited", keep_values_for=timedelta(days=180)),
                _source("forbidden", storage_allowed=False),
                _source("free"),
            ]
        ),
    )

    with time_machine.travel(NOW, tick=False):
        gone = await use_case.handle(ForgetExpiredRecordsCommand(), SYSTEM_ACTOR)

    assert gone == 2
    assert limited_old.kept is None
    assert forbidden.kept is None
    assert limited_new.kept is not None
    assert free.kept is not None


async def test_with_nothing_past_its_time_nothing_is_forgotten() -> None:
    """A quiet night says so with a nought."""
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    use_case = ForgetExpiredRecords(
        create_in_memory_enrichment_uow(repos),
        InMemoryAccessGuard(),
        ProviderRegistry([_source("limited", keep_values_for=timedelta(days=1))]),
    )

    assert await use_case.handle(ForgetExpiredRecordsCommand(), SYSTEM_ACTOR) == 0
