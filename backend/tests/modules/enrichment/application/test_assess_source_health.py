from app.modules.enrichment.adapters.persistence.in_memory_source_health_log import (
    InMemorySourceHealthLog,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.assess_source_health import (
    AssessSourceHealth,
    AssessSourceHealthQuery,
    SourceStatus,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.access import System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

FILMS = ProviderInfo(
    key="films",
    label="Film database",
    needs_api_key=True,
    kinds=(RecordKind(key="movie", label="Movies"),),
)
BOOKS = ProviderInfo(
    key="books", label="Book database", kinds=(RecordKind(key="book", label="Books"),)
)


async def _assess(
    enabled: list[str], *, films_key: bool, log: InMemorySourceHealthLog
) -> dict[str, SourceStatus]:
    films = InMemoryEnrichmentProvider(FILMS, {}, has_api_key=films_key)
    books = InMemoryEnrichmentProvider(BOOKS, {})
    statuses = await AssessSourceHealth(
        InMemoryAccessGuard(),
        ProviderRegistry([films, books]),
        InMemoryProviderSettings(enabled),
        log,
    ).handle(AssessSourceHealthQuery(), SYSTEM_ACTOR)
    return {status.key: status for status in statuses}


def test_it_is_a_system_query() -> None:
    """Only the Status page's own check runs it."""
    assert AssessSourceHealth.access == System()


async def test_every_source_is_listed_on_or_off_with_its_recent_calls() -> None:
    """Off sources are listed too, and outcomes come from the log."""
    log = InMemorySourceHealthLog()
    await log.failed("films", SourceFailure.TIMEOUT)

    statuses = await _assess(["films"], films_key=True, log=log)

    films, books = statuses["films"], statuses["books"]
    assert films.enabled is True
    assert films.key_missing is False
    assert films.health.last_failure is SourceFailure.TIMEOUT
    assert books.enabled is False
    assert books.label == "Book database"


async def test_a_missing_key_counts_only_when_the_source_is_on_and_needs_one() -> None:
    """A source that needs no key, or is off, is never short of one."""
    log = InMemorySourceHealthLog()

    on = await _assess(["films", "books"], films_key=False, log=log)
    off = await _assess([], films_key=False, log=log)

    assert on["films"].key_missing is True
    assert on["books"].key_missing is False
    assert off["films"].key_missing is False
