import asyncio

import pytest
from structlog.testing import capture_logs

from app.entrypoints.api.shared import process_metrics
from app.modules.system.adapters.persistence.in_memory_process_metrics_store import (
    InMemoryProcessMetricsStore,
)
from app.modules.system.adapters.persistence.unit_of_work import (
    create_in_memory_system_uow,
)
from app.modules.system.domain.metrics import SampleKind
from app.platform.config.api import get_api_settings


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> InMemoryProcessMetricsStore:
    """Saves go to an in-memory store instead of the database."""
    kept = InMemoryProcessMetricsStore()
    monkeypatch.setattr(
        process_metrics,
        "create_system_uow",
        lambda factory: create_in_memory_system_uow(process_metrics=kept),
    )
    monkeypatch.setattr(process_metrics, "get_session_factory", lambda: None)
    return kept


def _metrics(monkeypatch: pytest.MonkeyPatch, *, enabled: bool) -> None:
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", str(enabled).lower())
    get_api_settings.cache_clear()


async def test_a_save_keeps_the_counters_and_histograms_but_no_other_kind(
    monkeypatch: pytest.MonkeyPatch, store: InMemoryProcessMetricsStore
) -> None:
    """Only kinds that add up across processes are saved."""
    counted = [
        ("a", "counter", "A.", "a_total", (("x", "1"),), 2.0),
        ("b", "histogram", "B.", "b_count", (), 1.0),
        ("c", "gauge", "C.", "c", (), 5.0),
    ]
    monkeypatch.setattr(process_metrics, "counted_samples", lambda: counted)

    await process_metrics.save_process_metrics("web-a")

    saved = store.entries["web-a"][1]
    assert [(s.name, s.kind) for s in saved] == [
        ("a_total", SampleKind.COUNTER),
        ("b_count", SampleKind.HISTOGRAM),
    ]


async def test_a_failed_save_is_logged_and_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Counting must never take a web or scheduler worker down."""

    def broken(factory: object) -> object:
        raise ConnectionError

    monkeypatch.setattr(process_metrics, "create_system_uow", broken)
    monkeypatch.setattr(process_metrics, "get_session_factory", lambda: None)

    with capture_logs() as logs:
        await process_metrics.save_process_metrics("web-a")

    assert [entry["event"] for entry in logs] == ["process metrics not saved"]


async def test_nothing_is_saved_while_metrics_are_off(
    monkeypatch: pytest.MonkeyPatch, store: InMemoryProcessMetricsStore
) -> None:
    """A deployment with metrics off writes no row at all."""
    _metrics(monkeypatch, enabled=False)
    monkeypatch.setattr(process_metrics, "SAVE_INTERVAL_SECONDS", 0.01)

    async with process_metrics.saving_process_metrics("web-a"):
        await asyncio.sleep(0.05)

    assert store.entries == {}


async def test_counts_are_saved_while_running_and_once_more_on_stopping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loop saves on its interval, and leaving saves the last counts."""
    _metrics(monkeypatch, enabled=True)
    monkeypatch.setattr(process_metrics, "SAVE_INTERVAL_SECONDS", 0.01)
    saved: list[str] = []

    async def save(process_id: str) -> None:
        saved.append(process_id)

    monkeypatch.setattr(process_metrics, "save_process_metrics", save)

    async with process_metrics.saving_process_metrics("worker-1"):
        await asyncio.sleep(0.05)
        running = len(saved)

    assert running >= 1
    assert len(saved) == running + 1
    assert set(saved) == {"worker-1"}
