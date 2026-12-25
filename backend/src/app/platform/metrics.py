"""Count API requests for the Prometheus metrics endpoint.

The web server runs several worker processes, so a count kept in one process would
show a fraction of the traffic. The Prometheus client keeps each process's counts in
its own file in a shared directory (see `prepare_metrics_directory`) and adds them up
when read. Without that directory, as in a single process, the counts stay in memory.
Nothing is recorded while the deployment has metrics off.
"""

from functools import lru_cache
from typing import Final

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Histogram,
    disable_created_metrics,
    generate_latest,
    multiprocess,
)

from app.platform.config.api import get_api_settings, metrics_multiprocess_directory

# Without this a single process adds a `_created` series that several workers do not.
disable_created_metrics()  # type: ignore[no-untyped-call]

# Its own registry, so the scrape holds only what is listed in the metrics reference
# and not the client's default process and interpreter figures.
_REGISTRY = CollectorRegistry()


# From a few milliseconds to a slow import or export; the same for every route.
_DURATION_BUCKETS: Final = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)


@lru_cache(maxsize=1)
def _durations() -> Histogram:
    return Histogram(
        "menagerist_http_request_duration_seconds",
        "Time until the response started, by method and route pattern.",
        ["method", "route"],
        buckets=_DURATION_BUCKETS,
        registry=_REGISTRY,
    )


@lru_cache(maxsize=1)
def _requests() -> Counter:
    return Counter(
        "menagerist_http_requests",
        "API requests handled, by method, route pattern and status class.",
        ["method", "route", "status_class"],
        registry=_REGISTRY,
    )


def record_request(method: str, route: str, status: int, seconds: float) -> None:
    """Count one API request and note how long it took.

    `route` is the pattern the request matched, such as `/api/v1/items/{item_id}`,
    never the path it was sent to, so the number of series stays fixed.
    """
    if not get_api_settings().metrics_enabled:
        return
    status_class = f"{status // 100}xx"
    _requests().labels(method=method, route=route, status_class=status_class).inc()
    _durations().labels(method=method, route=route).observe(seconds)


def request_counts_text() -> bytes:
    """Render the request counts of every worker in the Prometheus text format."""
    directory = metrics_multiprocess_directory()
    if directory is None:
        return generate_latest(_REGISTRY)
    registry = CollectorRegistry()
    # The client ships no type for this constructor.
    multiprocess.MultiProcessCollector(registry, path=str(directory))  # type: ignore[no-untyped-call]
    return generate_latest(registry)
