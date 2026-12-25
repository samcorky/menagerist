"""Job-run entities, lifecycle transitions and execution ownership."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5, uuid7

from app.modules.scheduling.domain.errors import (
    InvalidRunTransitionError,
    LostClaimError,
)
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.jobs import JobDefinition, JobResult, Lane, Overlap
from app.shared_kernel.mixins import Identifiable
from app.shared_kernel.progress import ProgressSnapshot


def utc_instant(moment: datetime) -> datetime:
    """Require an aware timestamp and normalise DST folds to UTC."""
    if moment.utcoffset() is None:
        raise ValidationError("Timezone-aware datetimes are required")
    return moment.astimezone(UTC)


class RunStatus(StrEnum):
    """Persisted job-run lifecycle."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    ABANDONED = "abandoned"


@dataclass(frozen=True, slots=True, kw_only=True)
class RunTimes:
    """The times that sum up a job's kept runs; each is None when there is none."""

    # The latest scheduled occurrence, which leaves out runs started by hand.
    last_scheduled_for: datetime | None = None
    # When it last finished successfully, by schedule or by hand.
    last_success: datetime | None = None
    # When the oldest run still kept was created.
    first_run: datetime | None = None


@dataclass(kw_only=True, eq=False)
class JobRun(Identifiable):
    """A queued occurrence and its execution state."""

    job_key: str
    scheduled_for: datetime
    created_at: datetime
    lane: Lane = Lane.DEFAULT
    overlap: Overlap = Overlap.COALESCE
    deduplication_key: UUID | None = None
    requested_by: UUID | None = None
    status: RunStatus = RunStatus.QUEUED
    worker_id: str | None = None
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    progress: ProgressSnapshot | None = None
    # What this run was asked to do (a manual run's chosen inputs), and what it did.
    arguments: dict[str, Any] = field(default_factory=dict)
    result: JobResult | None = None

    def __post_init__(self) -> None:
        """Store schedule instants in UTC so DST folds compare correctly."""
        self.scheduled_for = utc_instant(self.scheduled_for)

    @classmethod
    def create(
        cls,
        *,
        job_key: str,
        scheduled_for: datetime,
        lane: Lane = Lane.DEFAULT,
        overlap: Overlap = Overlap.COALESCE,
        deduplication_key: UUID | None = None,
        requested_by: UUID | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> JobRun:
        """Create a queued run with domain-generated identity and creation time."""
        return cls(
            id=uuid7(),
            created_at=datetime.now(UTC),
            job_key=job_key,
            scheduled_for=scheduled_for,
            lane=lane,
            overlap=overlap,
            deduplication_key=deduplication_key,
            requested_by=requested_by,
            arguments=arguments or {},
        )

    @classmethod
    def for_schedule(cls, job: JobDefinition, fire: datetime) -> JobRun:
        """Create a fresh UUID7 run with a stable key for its scheduled occurrence."""
        fire = utc_instant(fire)
        return cls.create(
            job_key=job.job_key,
            lane=job.lane,
            overlap=job.overlap,
            scheduled_for=fire,
            deduplication_key=uuid5(
                NAMESPACE_URL, f"menagerist:{job.job_key}:{fire.isoformat()}"
            ),
        )

    def start(self, worker_id: str, now: datetime) -> None:
        """Claim a due queued run for one worker."""
        now = utc_instant(now)
        if self.status is not RunStatus.QUEUED or now < self.scheduled_for:
            raise InvalidRunTransitionError("Only a due queued run can start")
        self.status = RunStatus.RUNNING
        self.worker_id = worker_id
        self.started_at = now
        self.heartbeat_at = now

    def _assert_owner(self, worker_id: str) -> None:
        if self.status is not RunStatus.RUNNING or self.worker_id != worker_id:
            raise LostClaimError("The worker does not own this running job")

    def heartbeat(self, worker_id: str, now: datetime) -> None:
        """Renew the claimant's heartbeat without moving its timestamp backwards."""
        self._assert_owner(worker_id)
        now = utc_instant(now)
        self.heartbeat_at = max(now, self.heartbeat_at or now)

    def record_progress(self, worker_id: str, snapshot: ProgressSnapshot) -> None:
        """Keep the claimant's latest progress; only the owner of a running job may."""
        self._assert_owner(worker_id)
        self.progress = snapshot

    def finish(
        self,
        worker_id: str,
        status: RunStatus,
        now: datetime,
        *,
        error: str | None = None,
        result: JobResult | None = None,
    ) -> None:
        """Record the claimant's execution result.

        A handler's `result` is kept with the outcome, so the history can show it.

        A success drops the progress, which is ephemeral. A failure keeps it, so
        the run shows where it stopped.
        """
        self._assert_owner(worker_id)
        if status not in {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.SKIPPED}:
            raise InvalidRunTransitionError(
                "Execution must finish with a terminal outcome"
            )
        now = utc_instant(now)
        self.status = status
        self.finished_at = now
        self.error = error
        self.result = result
        if status is RunStatus.SUCCEEDED:
            self.progress = None

    def abandon(self, now: datetime) -> None:
        """Fence a crashed worker; abandoned work is never implicitly retried."""
        if self.status is not RunStatus.RUNNING:
            raise InvalidRunTransitionError("Only a running job can be abandoned")
        now = utc_instant(now)
        self.status = RunStatus.ABANDONED
        self.finished_at = now
        self.error = "heartbeat_expired"

    def abandon_if_stale(self, older_than: datetime, now: datetime) -> bool:
        """Abandon expired running work and report whether its state changed."""
        older_than = utc_instant(older_than)
        if (
            self.status is RunStatus.RUNNING
            and self.heartbeat_at is not None
            and self.heartbeat_at < older_than
        ):
            self.abandon(now)
            return True
        return False
