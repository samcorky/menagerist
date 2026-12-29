from typing import TYPE_CHECKING

import pytest
from prometheus_client import CollectorRegistry

from app.platform import metrics
from app.platform.config.api import ApiSettings, get_api_settings

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start each test with metrics unset and its own counter registry."""
    monkeypatch.delenv("MENAGERIST_API_METRICS_ENABLED", raising=False)
    made = (
        metrics._requests,
        metrics._durations,
        metrics._outbound,
        metrics._outbound_durations,
    )
    get_api_settings.cache_clear()
    for factory in made:
        factory.cache_clear()
    monkeypatch.setattr(metrics, "_REGISTRY", CollectorRegistry())
    yield
    get_api_settings.cache_clear()
    for factory in made:
        factory.cache_clear()


def _enable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", "true")
    get_api_settings.cache_clear()


def _values() -> dict[tuple[str, frozenset[tuple[str, str]]], float]:
    """Each counted series by name and labels."""
    return {
        (name, frozenset(labels)): value
        for _, _, _, name, labels, value in metrics.counted_samples()
    }


def test_metrics_are_off_by_default() -> None:
    """Nothing is exposed until the deployment asks."""
    assert ApiSettings().metrics_enabled is False


def test_nothing_is_counted_while_metrics_are_off() -> None:
    """No counter is made, so a process with metrics off has nothing to save."""
    metrics.record_request("GET", "/api/v1/me", 200, 0.01)
    metrics.record_outbound("tmdb", "2xx", 0.2)

    assert metrics.counted_samples() == []


def test_requests_are_counted_by_method_route_and_status_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The label is the route pattern and the class of status, not the status."""
    _enable(monkeypatch)

    metrics.record_request("GET", "/api/v1/items/{item_id}", 200, 0.02)
    metrics.record_request("GET", "/api/v1/items/{item_id}", 204, 0.3)
    metrics.record_request("POST", "/api/v1/items", 500, 7.0)

    values = _values()
    get = {("method", "GET"), ("route", "/api/v1/items/{item_id}")}
    total = "menagerist_http_requests_total"
    assert values[(total, frozenset({*get, ("status_class", "2xx")}))] == 2
    post = {("method", "POST"), ("route", "/api/v1/items"), ("status_class", "5xx")}
    assert values[(total, frozenset(post))] == 1


def test_durations_are_a_histogram_by_method_and_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each request lands in the bucket for how long it took; no status label."""
    _enable(monkeypatch)

    metrics.record_request("GET", "/api/v1/items", 200, 0.02)
    metrics.record_request("GET", "/api/v1/items", 500, 0.3)

    values = _values()
    labels = {("method", "GET"), ("route", "/api/v1/items")}
    bucket = "menagerist_http_request_duration_seconds_bucket"
    assert values[(bucket, frozenset({*labels, ("le", "0.025")}))] == 1
    assert values[(bucket, frozenset({*labels, ("le", "0.5")}))] == 2
    count = "menagerist_http_request_duration_seconds_count"
    assert values[(count, frozenset(labels))] == 2


def test_requests_out_are_counted_by_service_and_outcome_with_their_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One series per service and outcome, and a histogram per service."""
    _enable(monkeypatch)

    metrics.record_outbound("tmdb", "2xx", 0.2)
    metrics.record_outbound("tmdb", "2xx", 3.0)
    metrics.record_outbound("discogs", "timeout", 30.0)

    values = _values()
    total = "menagerist_outbound_requests_total"
    tmdb = frozenset({("service", "tmdb"), ("status_class", "2xx")})
    assert values[(total, tmdb)] == 2
    slow = frozenset({("service", "discogs"), ("status_class", "timeout")})
    assert values[(total, slow)] == 1
    bucket = "menagerist_outbound_request_duration_seconds_bucket"
    assert values[(bucket, frozenset({("service", "tmdb"), ("le", "0.25")}))] == 1
    assert values[(bucket, frozenset({("service", "tmdb"), ("le", "5.0")}))] == 2


def test_each_sample_carries_its_family_kind_and_help(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a process saves is enough to write the text format again elsewhere."""
    _enable(monkeypatch)
    metrics.record_outbound("tmdb", "2xx", 0.2)

    families = {(f, kind) for f, kind, *_ in metrics.counted_samples()}

    assert families == {
        ("menagerist_outbound_requests", "counter"),
        ("menagerist_outbound_request_duration_seconds", "histogram"),
    }
