from typing import TYPE_CHECKING

import pytest
from prometheus_client import CollectorRegistry

from app.platform import metrics
from app.platform.config.api import (
    ApiSettings,
    get_api_settings,
    metrics_multiprocess_directory,
    prepare_metrics_directory,
    remove_metrics_directory,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

DIRECTORY_VARIABLE = "PROMETHEUS_MULTIPROC_DIR"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start each test with no metrics settings and its own counter registry."""
    for name in (
        "MENAGERIST_API_METRICS_ENABLED",
        "MENAGERIST_API_METRICS_DIR",
        DIRECTORY_VARIABLE,
    ):
        monkeypatch.delenv(name, raising=False)
    get_api_settings.cache_clear()
    metrics._requests.cache_clear()
    metrics._durations.cache_clear()
    monkeypatch.setattr(metrics, "_REGISTRY", CollectorRegistry())
    yield
    get_api_settings.cache_clear()
    metrics._requests.cache_clear()
    metrics._durations.cache_clear()


def _enable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MENAGERIST_API_METRICS_ENABLED", "true")
    get_api_settings.cache_clear()


def test_metrics_are_off_by_default() -> None:
    """Nothing is exposed until the deployment asks."""
    assert ApiSettings().metrics_enabled is False
    assert ApiSettings().metrics_dir is None


def test_the_directory_reads_the_menagerist_name_and_the_clients(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The Prometheus client's own name works too, as `HTTP_PROXY` does."""
    monkeypatch.setenv(DIRECTORY_VARIABLE, str(tmp_path / "client"))
    assert ApiSettings().metrics_dir == tmp_path / "client"

    monkeypatch.setenv("MENAGERIST_API_METRICS_DIR", str(tmp_path / "ours"))
    assert ApiSettings().metrics_dir == tmp_path / "ours"


def test_requests_are_not_counted_while_metrics_are_off() -> None:
    """The counter is never made, so no file is written."""
    metrics.record_request("GET", "/api/v1/me", 200, 0.01)

    assert metrics.request_counts_text() == b""


def test_requests_are_counted_by_method_route_and_status_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The label is the route pattern and the class of status, not the status."""
    _enable(monkeypatch)

    metrics.record_request("GET", "/api/v1/items/{item_id}", 200, 0.02)
    metrics.record_request("GET", "/api/v1/items/{item_id}", 204, 0.3)
    metrics.record_request("POST", "/api/v1/items", 500, 7.0)

    text = metrics.request_counts_text().decode()
    expected = 'route="/api/v1/items/{item_id}",status_class="2xx"} 2.0'
    assert f'menagerist_http_requests_total{{method="GET",{expected}' in text
    assert 'method="POST",route="/api/v1/items",status_class="5xx"} 1.0' in text


def test_durations_are_a_histogram_by_method_and_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each request lands in the bucket for how long it took; no status label."""
    _enable(monkeypatch)

    metrics.record_request("GET", "/api/v1/items", 200, 0.02)
    metrics.record_request("GET", "/api/v1/items", 500, 0.3)

    text = metrics.request_counts_text().decode()
    base = 'menagerist_http_request_duration_seconds_bucket{le="%s",'
    labels = 'method="GET",route="/api/v1/items"}'
    assert (base % "0.025") + labels + " 1.0" in text
    assert (base % "0.5") + labels + " 2.0" in text
    count = "menagerist_http_request_duration_seconds_count"
    assert f"{count}{{{labels[:-1]}}} 2.0".replace("}}", "}") in text


def test_a_made_directory_is_shared_with_the_workers_and_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no directory set a new one is made, named for the app, and cleaned up."""
    _enable(monkeypatch)

    directory = prepare_metrics_directory()

    assert directory is not None
    assert directory.name.startswith("menagerist-metrics-")
    assert metrics_multiprocess_directory() == directory
    remove_metrics_directory(directory)
    assert not directory.exists()
    monkeypatch.delenv(DIRECTORY_VARIABLE)


def test_a_missing_directory_or_metrics_being_off_means_no_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The variable alone is not enough: metrics must be on and the folder there."""
    monkeypatch.setenv(DIRECTORY_VARIABLE, str(tmp_path))
    assert metrics_multiprocess_directory() is None
    _enable(monkeypatch)
    monkeypatch.setenv(DIRECTORY_VARIABLE, str(tmp_path / "missing"))
    assert metrics_multiprocess_directory() is None


def test_nothing_is_prepared_while_metrics_are_off() -> None:
    """The server makes no directory and sets no variable."""
    assert prepare_metrics_directory() is None
    assert metrics_multiprocess_directory() is None
    remove_metrics_directory(None)


def test_a_chosen_directory_keeps_other_files_and_is_never_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Only the client's own files are cleared, and the operator's mount stays."""
    _enable(monkeypatch)
    monkeypatch.setenv("MENAGERIST_API_METRICS_DIR", str(tmp_path))
    get_api_settings.cache_clear()
    (tmp_path / "counter_123.db").write_bytes(b"old")
    (tmp_path / "notes.txt").write_text("keep")

    directory = prepare_metrics_directory()
    remove_metrics_directory(directory)

    assert directory == tmp_path
    assert not (tmp_path / "counter_123.db").exists()
    assert (tmp_path / "notes.txt").read_text() == "keep"
    assert tmp_path.exists()
    monkeypatch.delenv(DIRECTORY_VARIABLE)


def test_a_chosen_directory_that_does_not_exist_is_made(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A mount point that is missing is created rather than failing the start."""
    _enable(monkeypatch)
    monkeypatch.setenv("MENAGERIST_API_METRICS_DIR", str(tmp_path / "a" / "b"))
    get_api_settings.cache_clear()

    assert prepare_metrics_directory() == tmp_path / "a" / "b"
    assert (tmp_path / "a" / "b").is_dir()
    monkeypatch.delenv(DIRECTORY_VARIABLE)


def test_counts_are_read_from_the_shared_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With a directory set, the text comes from the client's multiprocess reader."""
    _enable(monkeypatch)
    monkeypatch.setenv(DIRECTORY_VARIABLE, str(tmp_path))

    # No worker has written anything yet, so the combined view is empty but valid.
    assert metrics.request_counts_text() == b""
