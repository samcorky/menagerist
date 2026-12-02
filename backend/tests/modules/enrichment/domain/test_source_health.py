from datetime import UTC, datetime, timedelta

from app.modules.enrichment.domain.source_health import (
    FAILURES_BEFORE_WARNING,
    SourceFailure,
    SourceHealth,
)

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def test_a_source_never_asked_has_no_outcomes() -> None:
    """Nothing recorded is not a problem."""
    health = SourceHealth()

    assert health.last_call_at is None
    assert health.is_failing is False


def test_failures_count_up_and_a_success_resets_them() -> None:
    """The streak is of failures since the last success."""
    health = SourceHealth().failed(SourceFailure.TIMEOUT, NOW)
    health = health.failed(SourceFailure.UNREACHABLE, NOW + timedelta(seconds=1))

    assert health.failure_streak == 2
    assert health.last_failure is SourceFailure.UNREACHABLE

    later = NOW + timedelta(seconds=2)
    health = health.succeeded(later)

    assert health.failure_streak == 0
    assert health.last_success_at == later
    assert health.last_failure is SourceFailure.UNREACHABLE
    assert health.last_call_at == later


def test_only_several_failures_in_a_row_count_as_failing() -> None:
    """One failure is ordinary; the threshold is what warns."""
    health = SourceHealth()
    for _ in range(FAILURES_BEFORE_WARNING - 1):
        health = health.failed(SourceFailure.TIMEOUT, NOW)
    assert health.is_failing is False

    assert health.failed(SourceFailure.TIMEOUT, NOW).is_failing is True
