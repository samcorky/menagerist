"""Bridge a module's on-demand job requests to the scheduling queue."""

from typing import TYPE_CHECKING

from app.entrypoints.api.shared.bridges.scheduling_job_queue import SchedulingJobQueue
from app.entrypoints.api.shared.job_catalogue import get_job_catalogue
from app.modules.scheduling.adapters.persistence.unit_of_work import (
    create_scheduling_uow,
)
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    from app.shared_kernel.job_queue import JobQueue

__all__ = ["SchedulingJobQueue", "get_job_queue"]


def get_job_queue() -> JobQueue:
    """The queue for this process, over the database and the job catalogue."""
    factory = get_session_factory()
    return SchedulingJobQueue(
        lambda: create_scheduling_uow(factory), get_job_catalogue().registry
    )
