import asyncio
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from prometheus_client import CollectorRegistry
from prometheus_client.parser import text_string_to_metric_families
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.access_guard import RoleAccessGuard
from app.entrypoints.api.shared.access_policy import OwnerAccessPolicy
from app.entrypoints.api.shared.authorisation import RoleAuthorisationAdapter
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.process_metrics import _samples
from app.modules.system.adapters.api.dependencies import get_get_metrics_use_case
from app.modules.system.adapters.persistence.in_memory_process_metrics_store import (
    InMemoryProcessMetricsStore,
)
from app.modules.system.adapters.platform.in_memory_app_info_adapter import (
    InMemoryAppInfoAdapter,
)
from app.modules.system.adapters.platform.in_memory_metrics_reader import (
    InMemoryMetricsReader,
)
from app.modules.system.application.get_metrics import GetMetrics, MetricsSources
from app.modules.system.domain.app_info import AppInfo
from app.modules.system.domain.metrics import JobSuccess, MetricsSnapshot
from app.platform import metrics
from app.platform.config.api import get_api_settings
from app.shared_kernel.actor import Actor

SNAPSHOT = MetricsSnapshot(
    job_runs=(),
    job_last_success=(
        JobSuccess(job="backup", at=datetime(2026, 12, 1, 3, 0, tzinfo=UTC)),
    ),
    items=12,
    users=2,
    media_bytes=2048,
    database_bytes=4096,
)
if TYPE_CHECKING:
    from fastapi import FastAPI

PATH = "/api/v1/system/metrics"


@pytest.fixture(autouse=True)
def _metrics_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test counts into its own registry with the deployment's setting unset."""
    monkeypatch.delenv("MENAGERIST_API_METRICS_ENABLED", raising=False)
    get_api_settings.cache_clear()
    for made in (
        metrics._requests,
        metrics._durations,
        metrics._outbound,
        metrics._outbound_durations,
    ):
        made.cache_clear()
    monkeypatch.setattr(metrics, "_REGISTRY", CollectorRegistry())


def _app(
    role: str, *, enabled: bool, store: InMemoryProcessMetricsStore | None = None
) -> FastAPI:
    app = create_app()
    kept = store or InMemoryProcessMetricsStore()
    actor = Actor(id=uuid.UUID(int=7), roles=frozenset({role}))
    app.dependency_overrides[get_current_actor] = lambda: actor
    guard = RoleAccessGuard(RoleAuthorisationAdapter(), OwnerAccessPolicy())
    app.dependency_overrides[get_get_metrics_use_case] = lambda: GetMetrics(
        MetricsSources(
            reader=InMemoryMetricsReader(SNAPSHOT),
            app_info=InMemoryAppInfoAdapter(
                AppInfo(name="menagerist", version="1.2.3", migration_head=("abc",))
            ),
            process_metrics=kept,
            enabled=enabled,
        ),
        guard,
    )
    return app


def _save(store: InMemoryProcessMetricsStore) -> None:
    """Save this process's counts, as its once-a-minute save would."""
    asyncio.run(store.save("web-test", _samples(), datetime.now(UTC)))


def test_an_administrator_reads_prometheus_text() -> None:
    """The body is the exposition format, never cached."""
    response = TestClient(_app("admin", enabled=True)).get(PATH)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert response.headers["cache-control"] == "no-store"
    assert 'menagerist_info{version="1.2.3"} 1.0' in response.text
    assert "menagerist_items 12.0" in response.text


def test_a_member_is_forbidden() -> None:
    """Only administrators may read it."""
    assert TestClient(_app("member", enabled=True)).get(PATH).status_code == 403


def test_it_answers_not_found_while_the_deployment_has_metrics_off() -> None:
    """The route exists in the schema but there is nothing to read."""
    response = TestClient(_app("admin", enabled=False)).get(PATH)

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    documented = create_app().openapi()["paths"][PATH]["get"]["responses"]["404"]
    example = documented["content"]["application/problem+json"]["example"]
    assert response.json()["detail"] == example["detail"]


def test_a_member_cannot_tell_whether_metrics_are_on() -> None:
    """Without the permission the answer is the same either way."""
    on = TestClient(_app("member", enabled=True)).get(PATH)
    off = TestClient(_app("member", enabled=False)).get(PATH)

    assert on.status_code == off.status_code == 403


def test_the_route_is_in_the_openapi_schema_whatever_the_setting() -> None:
    """The generated client always has it."""
    operation = create_app().openapi()["paths"][PATH]["get"]

    assert operation["operationId"] == "get_metrics"
    assert set(operation["responses"]) >= {"200", "401", "403", "404"}


def test_requests_are_counted_but_the_scrape_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scrape shows earlier traffic by route pattern and does not count itself."""
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", "true")
    get_api_settings.cache_clear()
    store = InMemoryProcessMetricsStore()
    client = TestClient(_app("admin", enabled=True, store=store))

    client.get("/api/v1/system/version")
    client.get("/api/v1/does-not-exist/" + uuid.uuid4().hex)
    _save(store)
    first = client.get(PATH).text
    _save(store)
    second = client.get(PATH).text

    expected = 'route="/api/v1/system/version",status_class="2xx"} 1.0'
    assert f'menagerist_http_requests_total{{method="GET",{expected}' in first
    assert 'route="unmatched"' in first
    assert PATH not in first
    assert PATH not in second


def test_the_documented_example_has_the_families_the_real_output_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Swagger's example must not drift: same metrics, types, help and label names."""
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", "true")
    get_api_settings.cache_clear()
    store = InMemoryProcessMetricsStore()
    client = TestClient(_app("admin", enabled=True, store=store))
    client.get("/api/v1/system/version")
    metrics.record_outbound("tmdb", "2xx", 0.3)
    _save(store)
    real = client.get(PATH).text
    documented = create_app().openapi()["paths"][PATH]["get"]["responses"]["200"][
        "content"
    ]["text/plain"]["example"]

    def shape(text: str) -> dict[str, tuple[str, str, frozenset[str]]]:
        return {
            family.name: (
                family.type,
                family.documentation,
                frozenset(
                    label
                    for sample in family.samples
                    for label in sample.labels
                    if label != "le"
                ),
            )
            for family in text_string_to_metric_families(text)
        }

    real_shape = shape(real)
    documented_shape = shape(documented)
    # The worker has never reported in the test, so its family is only documented.
    real_shape.setdefault(
        "menagerist_worker_last_heartbeat_timestamp_seconds",
        documented_shape["menagerist_worker_last_heartbeat_timestamp_seconds"],
    )
    # Documented with one job, route and area; the real output has none in this test.
    for name in ("menagerist_job_runs", "menagerist_storage_free_bytes"):
        real_shape[name] = (*real_shape[name][:2], documented_shape[name][2])

    assert documented_shape == real_shape


def test_the_counts_of_other_processes_are_added_to_this_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scheduler worker's requests out show beside the web server's, summed."""
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", "true")
    get_api_settings.cache_clear()
    store = InMemoryProcessMetricsStore()
    metrics.record_outbound("tmdb", "2xx", 0.3)
    _save(store)
    asyncio.run(store.save("worker-1", _samples(), datetime.now(UTC)))

    text = TestClient(_app("admin", enabled=True, store=store)).get(PATH).text

    total = 'menagerist_outbound_requests_total{service="tmdb",status_class="2xx"}'
    assert f"{total} 2.0" in text
