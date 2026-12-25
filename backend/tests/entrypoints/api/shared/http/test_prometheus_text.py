from datetime import UTC, datetime

from prometheus_client.parser import text_string_to_metric_families

from app.entrypoints.api.shared.http.prometheus_text import render_metrics
from app.modules.system.application.get_metrics import Metrics
from app.modules.system.domain.metrics import (
    JobRunCount,
    JobSuccess,
    MetricsSnapshot,
    SignInLocks,
    StorageFree,
)

SNAPSHOT = MetricsSnapshot(
    job_runs=(
        JobRunCount(job="backup", status="succeeded", count=3),
        JobRunCount(job="backup", status="failed", count=1),
    ),
    job_last_success=(
        JobSuccess(job="backup", at=datetime(2026, 12, 1, 3, 0, tzinfo=UTC)),
    ),
    items=12,
    users=2,
    media_bytes=2048,
    database_bytes=4096,
    sign_in_locks=SignInLocks(accounts=1, unknown_names=4, addresses=2),
    worker_last_heartbeat=datetime(2026, 12, 25, 9, 0, tzinfo=UTC),
    storage_free=(
        StorageFree(area="media", free_bytes=1000),
        StorageFree(area="backup", free_bytes=2000),
    ),
)


def _samples() -> dict[str, list[tuple[dict[str, str], float]]]:
    text = render_metrics(Metrics(version="1.2.3", snapshot=SNAPSHOT)).decode()
    found: dict[str, list[tuple[dict[str, str], float]]] = {}
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            found.setdefault(sample.name, []).append((sample.labels, sample.value))
    return found


def test_the_instance_numbers_are_written_as_gauges() -> None:
    """Each figure is one sample, with the version and job names as the only labels."""
    samples = _samples()

    assert samples["menagerist_info"] == [({"version": "1.2.3"}, 1)]
    assert samples["menagerist_items"] == [({}, 12)]
    assert samples["menagerist_users"] == [({}, 2)]
    assert samples["menagerist_media_bytes"] == [({}, 2048)]
    assert samples["menagerist_database_bytes"] == [({}, 4096)]
    assert samples["menagerist_job_runs"] == [
        ({"job": "backup", "status": "succeeded"}, 3),
        ({"job": "backup", "status": "failed"}, 1),
    ]
    assert samples["menagerist_job_last_success_timestamp_seconds"] == [
        ({"job": "backup"}, datetime(2026, 12, 1, 3, 0, tzinfo=UTC).timestamp())
    ]


def test_sign_in_locks_heartbeat_and_free_space_are_gauges() -> None:
    """Locks by kind, the worker's last report and the space behind each area."""
    samples = _samples()

    assert samples["menagerist_sign_in_locked"] == [
        ({"kind": "account"}, 1),
        ({"kind": "unknown_name"}, 4),
        ({"kind": "address"}, 2),
    ]
    assert samples["menagerist_worker_last_heartbeat_timestamp_seconds"] == [
        ({}, datetime(2026, 12, 25, 9, 0, tzinfo=UTC).timestamp())
    ]
    assert samples["menagerist_storage_free_bytes"] == [
        ({"area": "media"}, 1000),
        ({"area": "backup"}, 2000),
    ]


def test_a_worker_that_never_reported_has_no_heartbeat_sample() -> None:
    """Absent is honest: an alert on the metric missing catches it."""
    quiet = MetricsSnapshot(
        job_runs=(),
        job_last_success=(),
        items=0,
        users=0,
        media_bytes=0,
        database_bytes=0,
    )

    text = render_metrics(Metrics(version="1", snapshot=quiet)).decode()

    assert "menagerist_worker_last_heartbeat" not in text
    assert 'menagerist_sign_in_locked{kind="account"} 0.0' in text


def test_no_label_names_a_person_an_item_or_a_path() -> None:
    """The label set is fixed: only these names ever appear."""
    allowed = {"version", "job", "status", "kind", "area"}

    labels = {name for rows in _samples().values() for row, _ in rows for name in row}

    assert labels <= allowed
