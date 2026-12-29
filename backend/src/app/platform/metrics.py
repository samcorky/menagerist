"""Count API requests and requests to other services, in this process.

Each process keeps its own counts in memory and saves them every minute (see
`counted_samples`), so a scrape from any container adds up every web worker and
scheduler worker. Nothing is recorded while the deployment has metrics off.
"""

from functools import lru_cache
from typing import Final

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Histogram,
    disable_created_metrics,
)

from app.platform.config.api import get_api_settings

type CountedSample = tuple[str, str, str, str, tuple[tuple[str, str], ...], float]

# Without this each series carries a `_created` time, which cannot be added up
# across processes.
disable_created_metrics()  # type: ignore[no-untyped-call]

# Its own registry, so what is saved holds only what is listed in the metrics reference
# and not the client's default process and interpreter figures.
_REGISTRY = CollectorRegistry()


# From a quick source reply to the longest a request out may take.
_OUTBOUND_BUCKETS: Final = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)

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


@lru_cache(maxsize=1)
def _outbound_durations() -> Histogram:
    return Histogram(
        "menagerist_outbound_request_duration_seconds",
        "Time until a request to another service finished, redirects included.",
        ["service"],
        buckets=_OUTBOUND_BUCKETS,
        registry=_REGISTRY,
    )


@lru_cache(maxsize=1)
def _outbound() -> Counter:
    return Counter(
        "menagerist_outbound_requests",
        "Requests made to other services, by service and status class.",
        ["service", "status_class"],
        registry=_REGISTRY,
    )


def record_outbound(service: str, outcome: str, seconds: float) -> None:
    """Count one request to another service and note how long it took.

    `service` is a fixed name such as `tmdb`; `outcome` is a status class such as
    `2xx`, or `timeout` or `error` for a request that got no reply.
    """
    if not get_api_settings().metrics_enabled:
        return
    _outbound().labels(service=service, status_class=outcome).inc()
    _outbound_durations().labels(service=service).observe(seconds)


def counted_samples() -> list[CountedSample]:
    """What this process has counted since it started, as plain values.

    Each is the metric's name, its kind (`counter` or `histogram`), its help text,
    the series name, its labels and its value.
    """
    found: list[CountedSample] = []
    for family in _REGISTRY.collect():
        for sample in family.samples:
            found.append(
                (
                    family.name,
                    family.type,
                    family.documentation,
                    sample.name,
                    tuple(sample.labels.items()),
                    float(sample.value),
                )
            )
    return found
