from datetime import UTC, datetime, timedelta
from typing import NoReturn

from app.entrypoints.api.shared.bridges.enrichment_sources_check import (
    CHECK_FAILED_KEY,
    EnrichmentSourcesCheck,
    observe,
    source_key,
)
from app.modules.enrichment.application.assess_source_health import SourceStatus
from app.modules.enrichment.domain.source_health import (
    FAILURES_BEFORE_WARNING,
    SourceFailure,
    SourceHealth,
)
from app.modules.system.domain.readiness import CheckStatus

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
EARLIER = NOW - timedelta(hours=2)


def status(
    *,
    enabled: bool = True,
    key_missing: bool = False,
    health: SourceHealth | None = None,
) -> SourceStatus:
    """TMDB as the query would report it."""
    return SourceStatus(
        key="tmdb",
        label="TMDB",
        enabled=enabled,
        key_missing=key_missing,
        health=health or SourceHealth(),
    )


def failing(times: int) -> SourceHealth:
    """A source that answered earlier and has failed `times` in a row since."""
    health = SourceHealth().succeeded(EARLIER)
    for _ in range(times):
        health = health.failed(SourceFailure.RATE_LIMITED, NOW)
    return health


def test_keys_are_camel_case_under_sources() -> None:
    """The Status page turns the key into the label."""
    assert source_key("open_library") == "sources:openLibrary"
    assert source_key("tmdb") == "sources:tmdb"


def test_a_source_that_is_off_is_not_a_problem() -> None:
    """Off is shown as off, even with a missing key or failures behind it."""
    row = observe(status(enabled=False, health=failing(9)), NOW)

    assert (row.observed_value, row.status, row.output) == (
        "off",
        CheckStatus.PASS,
        None,
    )


def test_a_missing_key_warns_at_once() -> None:
    """A source that can never work says so without waiting for failures."""
    row = observe(status(key_missing=True), NOW)

    assert row.observed_value == "no-key"
    assert row.status is CheckStatus.WARN
    assert row.output is not None
    assert "no API key" in row.output


def test_a_source_not_yet_asked_is_on() -> None:
    """No calls is the honest answer after a restart."""
    row = observe(status(), NOW)

    assert (row.observed_value, row.status) == ("on", CheckStatus.PASS)


def test_a_source_that_answered_is_timed_by_its_last_call() -> None:
    """The time is when the source last answered, not when the page looked."""
    row = observe(status(health=SourceHealth().succeeded(EARLIER)), NOW)

    assert (row.observed_value, row.status, row.time) == (
        "answering",
        CheckStatus.PASS,
        EARLIER,
    )


def test_a_few_failures_show_the_kind_without_warning() -> None:
    """One failure is ordinary on the open internet."""
    row = observe(status(health=failing(FAILURES_BEFORE_WARNING - 1)), NOW)

    assert (row.observed_value, row.status, row.output) == (
        "rate-limited",
        CheckStatus.PASS,
        None,
    )


def test_several_failures_in_a_row_warn_with_why_and_the_last_success() -> None:
    """The warning says how many, why, and when it last worked."""
    row = observe(status(health=failing(FAILURES_BEFORE_WARNING)), NOW)

    assert row.status is CheckStatus.WARN
    assert row.time == NOW
    assert row.output == " ".join(
        [
            f"The last {FAILURES_BEFORE_WARNING} lookups at TMDB failed:",
            "it asked Menagerist to slow down.",
            "It last answered 2026-12-01 10:00 UTC.",
        ]
    )


async def test_the_check_reports_every_source() -> None:
    """Each source the query returns gets its own line."""
    books = SourceStatus(
        key="open_library",
        label="Open Library",
        enabled=False,
        key_missing=False,
        health=SourceHealth(),
    )

    async def assess() -> list[SourceStatus]:
        return [books, status()]

    rows = await EnrichmentSourcesCheck(assess).run()

    assert list(rows) == ["sources:openLibrary", "sources:tmdb"]
    assert rows["sources:openLibrary"].observed_value == "off"
    assert rows["sources:tmdb"].observed_value == "on"


async def test_a_check_that_cannot_run_only_warns() -> None:
    """Readiness never fails because the sources could not be read."""

    async def assess() -> NoReturn:
        raise RuntimeError

    rows = await EnrichmentSourcesCheck(assess).run()

    assert rows[CHECK_FAILED_KEY].status is CheckStatus.WARN
    assert rows[CHECK_FAILED_KEY].observed_value == "unknown"
