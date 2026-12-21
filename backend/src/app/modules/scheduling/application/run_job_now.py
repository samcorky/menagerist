"""Submit an administrative manual run through the transaction-bound queue."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from app.modules.scheduling.application.permissions import SchedulingPermission
from app.modules.scheduling.domain.errors import (
    RunNowNotAllowedError,
    RunNowRequirementError,
)
from app.modules.scheduling.domain.job_run import JobRun, utc_instant
from app.modules.scheduling.ports.unit_of_work import SchedulingUnitOfWork
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.scheduling.domain.registry import JobRegistry
    from app.modules.scheduling.ports.job_input_validator import JobInputValidator
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.jobs import JobDefinition


@dataclass(frozen=True, kw_only=True)
class RunJobNowCommand:
    """The registered job key, request timestamp and the inputs chosen for this run."""

    job_key: str
    now: datetime
    arguments: dict[str, Any] = field(default_factory=dict)


class RunJobNow(CommandHandler[SchedulingUnitOfWork, RunJobNowCommand, JobRun]):
    """Reuse active work for repeated requests instead of stacking manual runs."""

    access: ClassVar[Access] = Requires(SchedulingPermission.RUN)

    def __init__(
        self,
        uow: SchedulingUnitOfWork,
        guard: AccessGuard,
        registry: JobRegistry,
        validator: JobInputValidator,
    ) -> None:
        super().__init__(uow, guard)
        self._registry = registry
        self._validator = validator

    async def _handle(self, request: RunJobNowCommand, actor: Actor) -> JobRun:
        job = self._registry.get(request.job_key)
        if not job.run_now_allowed:
            raise RunNowNotAllowedError(job.job_key)
        arguments = self._arguments(job, request.arguments)
        run = JobRun.create(
            job_key=job.job_key,
            scheduled_for=utc_instant(request.now),
            lane=job.lane,
            overlap=job.overlap,
            requested_by=None if actor.id == SYSTEM_ACTOR.id else actor.id,
            arguments=arguments,
        )
        async with self._uow as repos:
            accepted = await repos.queue.enqueue(run, deduplicate_active=True)
            await self._uow.commit()
        return accepted

    def _arguments(self, job: JobDefinition, given: dict[str, Any]) -> dict[str, Any]:
        """The inputs this run will use: the declared defaults with the given values.

        A job with no inputs takes none. The values are checked the way item fields
        are, and a job that is only safe by hand with certain values refuses others.
        """
        if job.inputs is None:
            if given:
                raise ValidationError(f"{job.job_key} has no inputs")
            return {}
        self._validator.validate(job.inputs, given)
        merged = job.arguments_with_defaults(given)
        if any(merged.get(key) != value for key, value in job.run_now_requires.items()):
            raise RunNowRequirementError(job.job_key)
        return merged
