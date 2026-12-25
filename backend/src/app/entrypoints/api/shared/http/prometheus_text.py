"""Write the instance's metrics in the Prometheus text exposition format."""

from typing import TYPE_CHECKING

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily

from app.platform.metrics import request_counts_text

if TYPE_CHECKING:
    from collections.abc import Iterator

    from prometheus_client.core import Metric

    from app.modules.system.application.get_metrics import Metrics


class _InstanceCollector:
    """The numbers read from the instance, as gauges."""

    def __init__(self, metrics: Metrics) -> None:
        self._metrics = metrics

    def collect(self) -> Iterator[Metric]:
        """Yield every instance metric."""
        snapshot = self._metrics.snapshot

        info = GaugeMetricFamily(
            "menagerist_info", "The installed version.", labels=["version"]
        )
        info.add_metric([self._metrics.version], 1)
        yield info

        runs = GaugeMetricFamily(
            "menagerist_job_runs",
            "Kept scheduled-job runs, by job and state. Old runs are pruned.",
            labels=["job", "status"],
        )
        for run in snapshot.job_runs:
            runs.add_metric([run.job, run.status], run.count)
        yield runs

        success = GaugeMetricFamily(
            "menagerist_job_last_success_timestamp_seconds",
            "When each scheduled job last finished successfully.",
            labels=["job"],
        )
        for last in snapshot.job_last_success:
            success.add_metric([last.job], last.at.timestamp())
        yield success

        locks = GaugeMetricFamily(
            "menagerist_sign_in_locked",
            "Sign-in locks held now: accounts, unknown names and client addresses.",
            labels=["kind"],
        )
        locked = snapshot.sign_in_locks
        locks.add_metric(["account"], locked.accounts)
        locks.add_metric(["unknown_name"], locked.unknown_names)
        locks.add_metric(["address"], locked.addresses)
        yield locks

        if snapshot.worker_last_heartbeat is not None:
            heartbeat = GaugeMetricFamily(
                "menagerist_worker_last_heartbeat_timestamp_seconds",
                "When a scheduler worker last reported in.",
            )
            heartbeat.add_metric([], snapshot.worker_last_heartbeat.timestamp())
            yield heartbeat

        free = GaugeMetricFamily(
            "menagerist_storage_free_bytes",
            "Free space on the disk behind each storage area.",
            labels=["area"],
        )
        for storage in snapshot.storage_free:
            free.add_metric([storage.area], storage.free_bytes)
        yield free

        for name, help_text, value in (
            ("menagerist_items", "Items that are not in the bin.", snapshot.items),
            ("menagerist_users", "People with an account.", snapshot.users),
            (
                "menagerist_media_bytes",
                "Size of the stored original files.",
                snapshot.media_bytes,
            ),
            (
                "menagerist_database_bytes",
                "Size of the database on disk.",
                snapshot.database_bytes,
            ),
        ):
            gauge = GaugeMetricFamily(name, help_text)
            gauge.add_metric([], value)
            yield gauge


def render_metrics(metrics: Metrics) -> bytes:
    """Return the instance gauges followed by the request counts of every worker."""
    registry = CollectorRegistry()
    registry.register(_InstanceCollector(metrics))
    return generate_latest(registry) + request_counts_text()
