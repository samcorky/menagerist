"""What an operator's monitoring reads from the instance, as plain numbers."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from collections.abc import Iterable


class MetricsDisabledError(NotFoundError):
    """The deployment has not turned metrics on, so there is nothing to read."""

    def __init__(self) -> None:
        super().__init__("Metrics are not turned on for this deployment.")


@dataclass(frozen=True, kw_only=True)
class JobRunCount:
    """How many kept runs of one job are in one state."""

    job: str
    status: str
    count: int


@dataclass(frozen=True, kw_only=True)
class JobSuccess:
    """When one job last finished successfully."""

    job: str
    at: datetime


@dataclass(frozen=True, kw_only=True)
class SignInLocks:
    """What sign-in protection is holding locked now; counts only, no names."""

    accounts: int = 0
    # Locked sign-in names that match no account, which is what guessing looks like.
    unknown_names: int = 0
    addresses: int = 0


@dataclass(frozen=True, kw_only=True)
class StorageFree:
    """The free space on the disk behind one storage area."""

    area: str
    free_bytes: int


# How long until a process that stopped saving is taken to have stopped; a running
# one saves far more often.
PROCESS_COUNTS_FRESH_FOR = timedelta(minutes=10)

# Where the counts of stopped processes are added together, so that the totals a
# scrape reports only ever go up, as Prometheus expects of a counter.
RETIRED_PROCESS = "retired"


class SampleKind(StrEnum):
    """The kinds of counted metric a process keeps; only these add up across them."""

    COUNTER = "counter"
    HISTOGRAM = "histogram"


@dataclass(frozen=True, kw_only=True)
class ProcessSample:
    """One value a web or scheduler process has counted since it started.

    `family` is the metric, such as `menagerist_outbound_requests`, and `name` the
    series within it, such as `menagerist_outbound_requests_total` or a histogram's
    `_bucket`. Labels are fixed names such as a route pattern or a service, never a
    person, item or path.
    """

    family: str
    kind: SampleKind
    help: str
    name: str
    labels: tuple[tuple[str, str], ...]
    value: float


def add_up(processes: Iterable[Iterable[ProcessSample]]) -> tuple[ProcessSample, ...]:
    """Each series once, with the values of every process added together.

    Series keep the order they were first seen in, so a histogram's buckets stay in
    order.
    """
    totals: dict[tuple[str, str, tuple[tuple[str, str], ...]], ProcessSample] = {}
    for samples in processes:
        for sample in samples:
            key = (sample.family, sample.name, sample.labels)
            seen = totals.get(key)
            totals[key] = (
                sample
                if seen is None
                else ProcessSample(
                    family=seen.family,
                    kind=seen.kind,
                    help=seen.help,
                    name=seen.name,
                    labels=seen.labels,
                    value=seen.value + sample.value,
                )
            )
    return tuple(totals.values())


@dataclass(frozen=True, kw_only=True)
class MetricsSnapshot:
    """The numbers read from the database and storage at one moment.

    None of them is per person, per item or per path, so what a scrape exposes stays
    small and the same shape however large the collection grows.
    """

    job_runs: tuple[JobRunCount, ...]
    job_last_success: tuple[JobSuccess, ...]
    items: int
    users: int
    media_bytes: int
    database_bytes: int
    sign_in_locks: SignInLocks = SignInLocks()
    # When any scheduler worker last reported in; `None` before one ever has.
    worker_last_heartbeat: datetime | None = None
    storage_free: tuple[StorageFree, ...] = ()
