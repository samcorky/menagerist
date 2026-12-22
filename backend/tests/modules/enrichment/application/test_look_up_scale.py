"""The lookup with many types, many matches and many people asking at once."""

import asyncio
import time
import uuid
from typing import TYPE_CHECKING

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
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.look_up_records import (
    RESULTS_PER_KIND,
    LookUpRecords,
    LookUpRecordsQuery,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import Candidate

PEOPLE = [Actor(id=uuid.UUID(int=n), roles=frozenset({"member"})) for n in range(1, 26)]
KINDS = ("movie", "tv", "person")
TYPES_EACH = 120
DELAY = 0.05


class _Slow(InMemoryEnrichmentProvider):
    """A source that takes a moment to answer, as an outside service does."""

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Wait, then answer as the in-memory source does."""
        await asyncio.sleep(DELAY)
        return await super().search(kind, text, limit=limit)


def _source() -> _Slow:
    info = ProviderInfo(
        key="films",
        label="Film database",
        kinds=tuple(RecordKind(key=kind, label=kind.title()) for kind in KINDS),
    )
    return _Slow(
        info,
        {
            kind: {f"{kind}-{n}": (f"Matrix {n}", {}) for n in range(30)}
            for kind in KINDS
        },
    )


async def _world(provider: _Slow, people: list[Actor]) -> LookUpRecords:
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    for person in people:
        for number in range(TYPES_EACH):
            type_id = uuid.uuid4()
            kind = KINDS[number % len(KINDS)]
            await repos.type_sources.replace_for_type(
                type_id,
                [TypeSource.create(person.id, type_id, "films", kind, {})],
                owner_id=person.id,
            )
    return LookUpRecords(
        repos,
        InMemoryAccessGuard(),
        ProviderRegistry([provider]),
        InMemoryProviderSettings(["films"]),
    )


async def test_hundreds_of_types_sharing_a_source_ask_it_once_for_each_kind() -> None:
    """Asking does not grow with the types: three kinds, three requests."""
    provider = _source()
    lookup = await _world(provider, PEOPLE[:1])

    groups = await lookup.handle(LookUpRecordsQuery(text="matrix"), PEOPLE[0])

    assert provider.calls == len(KINDS)
    assert sorted(g.kind for g in groups) == sorted(KINDS)
    assert sum(len(g.type_ids) for g in groups) == TYPES_EACH
    assert all(len(g.records) == RESULTS_PER_KIND for g in groups)


async def test_a_source_is_asked_for_all_kinds_together_not_one_after_another() -> None:
    """Three kinds that each take a moment cost about one moment, not three."""
    provider = _source()
    lookup = await _world(provider, PEOPLE[:1])

    started = time.perf_counter()
    await lookup.handle(LookUpRecordsQuery(text="matrix"), PEOPLE[0])
    elapsed = time.perf_counter() - started

    assert elapsed < DELAY * 2.5


async def test_many_people_looking_up_at_once_each_see_their_own_types() -> None:
    """Twenty-five people at once finish in about one moment, each with their own."""
    provider = _source()
    lookup = await _world(provider, PEOPLE)

    started = time.perf_counter()
    answers = await asyncio.gather(
        *(lookup.handle(LookUpRecordsQuery(text="matrix"), person) for person in PEOPLE)
    )
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0
    assert provider.calls == len(PEOPLE) * len(KINDS)
    for groups in answers:
        assert sum(len(g.type_ids) for g in groups) == TYPES_EACH


async def test_a_record_matched_by_hundreds_of_items_lists_them_all() -> None:
    """A popular record with many copies reports every item that is matched to it."""
    provider = _source()
    lookup = await _world(provider, PEOPLE[:1])
    repos = lookup._repos
    items = [uuid.uuid4() for _ in range(500)]
    for item in items:
        await repos.links.add(
            EnrichmentLink.create(PEOPLE[0].id, item, "films", "movie", "movie-0", {})
        )

    groups = await lookup.handle(LookUpRecordsQuery(text="matrix"), PEOPLE[0])

    movies = next(g for g in groups if g.kind == "movie")
    matched = {r.candidate.external_id: r.item_ids for r in movies.records}
    assert set(matched["movie-0"]) == set(items)
