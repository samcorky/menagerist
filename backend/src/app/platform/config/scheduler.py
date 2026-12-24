"""Deployment settings for recurring background jobs."""

from functools import lru_cache
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator
from pydantic_settings import SettingsConfigDict

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import CSV, Duration, within
from app.platform.units import duration_of


class SchedulerSettings(
    MenageristBaseSettings, group="scheduler", label="Scheduled tasks"
):
    """Worker liveness and job history retention."""

    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)

    retired: ClassVar[dict[str, str]] = {
        "worker_heartbeat_timeout_seconds": "worker_heartbeat_timeout",
        "worker_heartbeat_interval_seconds": "worker_heartbeat_interval",
    }

    run_history_per_job: Annotated[
        int,
        Field(
            ge=1,
            title="Runs kept per task",
            description="Number of completed runs to retain for each job.",
        ),
        Tunable(),
    ] = 100
    worker_heartbeat_timeout: Annotated[
        Duration,
        within("1 s"),
        Field(
            description=(
                "How long without a worker heartbeat before liveness checks warn, "
                + "written as a time such as 5 min. At least 1 s."
            ),
        ),
    ] = "300 s"
    worker_heartbeat_interval: Annotated[
        Duration,
        within("1 s"),
        Field(
            description=(
                "How long between the worker's liveness heartbeats, written as a time "
                + "such as 60 s. At least 1 s."
            ),
        ),
    ] = "60 s"

    disabled_health_rules: CSV[
        Literal["overdue", "backlog", "stuck", "failing", "stale"]
    ] = Field(
        default=[],
        description=(
            "Job checks to switch off on the status page (CSV of overdue, backlog, "
            + "stuck, failing, stale); a switched-off check always shows as passing."
        ),
    )

    fail_on_job_health: bool = Field(
        default=False,
        description=(
            "Let a job whose definition asks for it make the instance unready "
            + "(`/health/ready` answers 503) when its health check fails, instead of "
            + "only warning on the status page. Off by default, because an unready "
            + "container can be taken out of a load balancer."
        ),
    )

    @model_validator(mode="after")
    def _heartbeat_interval_within_timeout(self) -> SchedulerSettings:
        """Require time for a worker to check in before its heartbeat expires."""
        if duration_of(self.worker_heartbeat_interval) >= duration_of(
            self.worker_heartbeat_timeout
        ):
            msg = "Worker heartbeat interval must be shorter than its timeout"
            raise ValueError(msg)
        return self


@lru_cache(maxsize=1)
def get_scheduler_settings() -> SchedulerSettings:
    """Return the cached scheduler settings."""
    return SchedulerSettings()
