"""What an operator's monitoring reads from the instance, as plain numbers."""

from dataclasses import dataclass
from datetime import datetime

from app.shared_kernel.errors import NotFoundError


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
