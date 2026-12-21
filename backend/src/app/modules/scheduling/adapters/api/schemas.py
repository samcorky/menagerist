"""Response bodies for the scheduling API."""

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.entrypoints.api.shared.progress_schemas import ProgressSnapshotResponse
from app.modules.scheduling.application.list_jobs import JobStatus  # noqa: TC001
from app.modules.scheduling.application.preview_schedule import SchedulePreview  # noqa: TC001
from app.modules.scheduling.domain.job_run import JobRun, RunStatus
from app.platform.request_model import RequestModel
from app.shared_kernel.jobs import Lane, MissedRun, Overlap

if TYPE_CHECKING:
    from pydantic.config import JsonDict


class SchedulePreviewResponse(BaseModel):
    """When a schedule would next run."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "timezone": "Europe/London",
                    "runs": [
                        "2026-10-29T03:00:00Z",
                        "2026-10-30T03:00:00Z",
                        "2026-10-31T03:00:00Z",
                    ],
                }
            ]
        }
    )

    timezone: str = Field(
        description="The instance timezone the schedule is read in (an IANA name)."
    )
    runs: list[datetime] = Field(
        description="The next runs as UTC instants, soonest first. Empty when off."
    )

    @classmethod
    def from_domain(cls, preview: SchedulePreview) -> SchedulePreviewResponse:
        """Build the response for a preview."""
        return cls(timezone=preview.timezone, runs=preview.runs)


RUN_EXAMPLE: JsonDict = {
    "id": "0198f3a2-7c1e-7a4b-9d2e-5b6c8f1a2b3c",
    "job_key": "backup.create",
    "status": "succeeded",
    "scheduled_for": "2026-10-28T03:00:00Z",
    "created_at": "2026-10-28T03:00:00Z",
    "started_at": "2026-10-28T03:00:02Z",
    "finished_at": "2026-10-28T03:01:10Z",
    "error": None,
    "requested_by": None,
    "arguments": {},
    "result": None,
}


def _humanise(job_key: str) -> str:
    """A readable fallback for a job whose module supplied no title."""
    words = job_key.rsplit(".", 1)[-1].replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:]


class JobResultResponse(BaseModel):
    """What a run did: a sentence and a few labelled counts."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "message": "Would remove 12 items and 3 connections.",
                    "counts": {"items": 12, "connections": 3},
                }
            ]
        }
    )

    message: str = Field(description="What the run did, in a sentence.")
    counts: dict[str, int] = Field(
        description="Labelled counts behind the sentence, such as items removed."
    )


class JobRunRequest(RequestModel):
    """The options chosen for one manual run."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"arguments": {"dry_run": True}}]}
    )

    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Values for the job's `inputs`, by name. Anything left out takes its "
            + "default. A job with no inputs takes none."
        ),
    )


class JobRunResponse(BaseModel):
    """One execution of a job."""

    model_config = ConfigDict(json_schema_extra={"examples": [RUN_EXAMPLE]})

    id: UUID = Field(description="The run's id.")
    job_key: str = Field(description="The key of the job it ran.")
    status: RunStatus
    scheduled_for: datetime = Field(
        description="The occurrence this run was created for, or when it was requested."
    )
    created_at: datetime = Field(description="When the run was queued.")
    started_at: datetime | None = Field(
        default=None, description="When it started; null while it waits."
    )
    finished_at: datetime | None = Field(
        default=None, description="When it finished; null until then."
    )
    error: str | None = Field(
        default=None, description="Why the run failed, when it did."
    )
    requested_by: UUID | None = Field(
        default=None, description="The administrator who ran it, when run by hand."
    )
    progress: ProgressSnapshotResponse | None = Field(
        default=None,
        description=(
            "How far a running job has got, or where a failed one stopped. "
            + "Empty once a run has succeeded."
        ),
    )
    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description="The options this run was started with; empty when it had none.",
    )
    result: JobResultResponse | None = Field(
        default=None,
        description="What the run did, when the job reports it; null otherwise.",
    )

    @classmethod
    def from_domain(cls, run: JobRun) -> JobRunResponse:
        """Build the response for a run."""
        return cls(
            id=run.id,
            job_key=run.job_key,
            status=run.status,
            scheduled_for=run.scheduled_for,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            error=run.error,
            requested_by=run.requested_by,
            progress=(
                None
                if run.progress is None
                else ProgressSnapshotResponse.model_validate(run.progress)
            ),
            arguments=run.arguments,
            result=(
                None
                if run.result is None
                else JobResultResponse(
                    message=run.result.message, counts=dict(run.result.counts)
                )
            ),
        )


class JobResponse(BaseModel):
    """A registered job with its effective schedule and current work."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "job_key": "backup.create",
                    "title": "Back up everything",
                    "description": "Saves a full copy of your collection.",
                    "lane": "heavy",
                    "overlap": "coalesce",
                    "missed_run": "run_once",
                    "run_now_allowed": True,
                    "confirm_required": False,
                    "schedule": "0 3 * * *",
                    "schedule_key": "backup.schedule",
                    "next_run_at": "2026-10-29T03:00:00Z",
                    "active_run": {
                        **RUN_EXAMPLE,
                        "status": "running",
                        "finished_at": None,
                    },
                    "last_run": RUN_EXAMPLE,
                }
            ]
        }
    )

    job_key: str = Field(description="The job's key, such as `backup`.")
    title: str = Field(description="What the task is called, in plain language.")
    description: str = Field(description="What the task does, in a sentence.")
    lane: Lane
    overlap: Overlap
    missed_run: MissedRun
    run_now_allowed: bool = Field(
        description="Whether it may be run by hand now, outside its schedule."
    )
    confirm_required: bool = Field(
        description="Whether the interface should ask before running it by hand."
    )
    inputs: dict[str, Any] | None = Field(
        default=None,
        description=(
            "The options a manual run can be given, as an attributes schema with a "
            + "default for each; null when the job has none."
        ),
    )
    run_now_requires: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Input values a manual run must have, for a job that is only safe to "
            + "start by hand with them, such as a dry run. Empty when none."
        ),
    )
    schedule: str | None = Field(
        description="The effective cron expression, or null when off or unscheduled."
    )
    schedule_key: str | None = Field(
        description="The setting that holds the schedule, or null when it has none."
    )
    next_run_at: datetime | None = Field(
        description="When it next fires, or null when it has no schedule."
    )
    active_run: JobRunResponse | None = Field(
        description="The run in progress, or the oldest one waiting."
    )
    last_run: JobRunResponse | None = Field(
        description="The most recent run of any kind, or null if it has never run."
    )

    @classmethod
    def from_domain(cls, status: JobStatus) -> JobResponse:
        """Build the response for a job's status."""
        job = status.definition
        return cls(
            job_key=job.job_key,
            title=job.title or _humanise(job.job_key),
            description=job.description,
            lane=job.lane,
            overlap=job.overlap,
            missed_run=job.missed_run,
            run_now_allowed=job.run_now_allowed,
            confirm_required=job.confirm_required,
            inputs=None if job.inputs is None else dict(job.inputs),
            run_now_requires=dict(job.run_now_requires),
            schedule=status.expression,
            schedule_key=job.schedule_key,
            next_run_at=status.next_run_at,
            active_run=(
                JobRunResponse.from_domain(status.active_run)
                if status.active_run
                else None
            ),
            last_run=(
                JobRunResponse.from_domain(status.last_run) if status.last_run else None
            ),
        )
