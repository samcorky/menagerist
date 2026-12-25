"""Portable job metadata contributed by each owning module."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from app.shared_kernel.errors import ValidationError


class Lane(StrEnum):
    """Independent worker capacity for ordinary and resource-heavy jobs."""

    DEFAULT = "default"
    HEAVY = "heavy"


class HealthRule(StrEnum):
    """Stable names for the job checks, so an operator or a job can refer to one."""

    OVERDUE = "overdue"
    BACKLOG = "backlog"
    STUCK = "stuck"
    FAILING = "failing"
    STALE = "stale"
    # What the modules' own rules say, and the scheduler's clock.
    OTHER = "other"


class Overlap(StrEnum):
    """How enqueueing handles already queued or running work."""

    SKIP = "skip"
    COALESCE = "coalesce"
    QUEUE = "queue"


class MissedRun(StrEnum):
    """Whether to catch up the latest missed occurrence."""

    SKIP = "skip"
    RUN_ONCE = "run_once"


MAX_RESULT_MESSAGE = 500
MAX_RESULT_COUNTS = 20


@dataclass(frozen=True, kw_only=True)
class JobResult:
    """What a run did, in a bounded shape a person can read in the run's history.

    A message and a few labelled counts, never free-form data, so a handler cannot
    store an unbounded blob.
    """

    message: str
    counts: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Keep the stored summary small."""
        if len(self.message) > MAX_RESULT_MESSAGE:
            raise ValidationError("A job result message is too long")
        if len(self.counts) > MAX_RESULT_COUNTS:
            raise ValidationError("A job result has too many counts")

    def to_dict(self) -> dict[str, Any]:
        """The stored form."""
        return {"message": self.message, "counts": dict(self.counts)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> JobResult:
        """Rebuild from the stored form."""
        return cls(
            message=str(data["message"]),
            counts={str(k): int(v) for k, v in data.get("counts", {}).items()},
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class JobSituation:
    """What the scheduler knows about a job when a module's own rule judges it."""

    now: datetime
    # The cron expression in force, or None while the schedule is off.
    schedule: str | None
    # When it last finished successfully, by schedule or by hand.
    last_success: datetime | None


# One sentence for the administrator when something is wrong, otherwise None.
type HealthAdvice = Callable[[JobSituation], Awaitable[str | None]]


# The kinds a run's inputs can be, from the field types an item's attributes use (the
# form draws them with the same inputs; a whole number is a number with `multipleOf`).
INPUT_TYPES = frozenset({"string", "number", "boolean"})


@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class JobDefinition:
    """Job policy without a handler, registry or engine dependency."""

    job_key: str
    lane: Lane = Lane.DEFAULT
    overlap: Overlap = Overlap.COALESCE
    missed_run: MissedRun = MissedRun.SKIP
    max_lateness: timedelta = timedelta(minutes=10)
    # Health thresholds for the status page; none of them change how a job runs.
    # An occurrence still unstarted this long after max_lateness counts as overdue.
    overdue_grace: timedelta = timedelta(minutes=5)
    # A run in progress for longer than this is reported as stuck.
    stuck_after: timedelta = timedelta(hours=1)
    # This many consecutive failed runs are reported as failing.
    failure_streak: int = 3
    # Reported as stale when it has not succeeded for this many of its own schedule
    # intervals (so it follows the schedule an administrator chooses); none to never.
    stale_after_intervals: int | None = None
    # Checks whose problem for this job makes the instance unready instead of warning,
    # once an operator has allowed that (`MENAGERIST_SCHEDULER_FAIL_ON_JOB_HEALTH`).
    fail_on: frozenset[HealthRule] = frozenset()
    # Rules only the owning module can judge. They warn on the administrators' status
    # page and may read the module's own data, so the public readiness check never runs
    # them and they cannot fail it.
    advice: tuple[HealthAdvice, ...] = ()
    schedule_key: str | None = None
    run_now_allowed: bool = True
    needs_setup_complete: bool = True
    # Asks the administrator to confirm before running by hand; for heavy or
    # disruptive work. It guides the interface and is not an access check.
    confirm_required: bool = False
    # Plain-language copy for administrators; the job key is for developers.
    title: str = ""
    description: str = ""
    # Options an administrator can choose for one manual run, as an attributes schema
    # (field-type shape). Every property has a default, so a scheduled run and a plain
    # "Run now" need no values.
    inputs: Mapping[str, Any] | None = None
    # Input values a manual run must have, for a job that is only safe to start by
    # hand with them (a dry run). Scheduled runs are not affected.
    run_now_requires: Mapping[str, Any] = field(default_factory=dict)

    def input_properties(self) -> Mapping[str, Any]:
        """The declared inputs by key, or none."""
        return {} if self.inputs is None else self.inputs.get("properties", {})

    def arguments_with_defaults(self, given: Mapping[str, Any]) -> dict[str, Any]:
        """The declared defaults, overridden by the values given."""
        merged = {key: spec["default"] for key, spec in self.input_properties().items()}
        return {**merged, **given}

    def __post_init__(self) -> None:
        """Reject unusable keys and catch-up windows."""
        if not self.job_key.strip():
            raise ValidationError("A job key is required")
        if self.max_lateness < timedelta():
            raise ValidationError("Maximum lateness cannot be negative")
        if self.overdue_grace < timedelta():
            raise ValidationError("Overdue grace cannot be negative")
        if self.stuck_after <= timedelta():
            raise ValidationError("Stuck threshold must be positive")
        if self.failure_streak < 1:
            raise ValidationError("Failure streak must be at least one")
        if self.stale_after_intervals is not None and self.stale_after_intervals < 1:
            raise ValidationError("Stale threshold must be at least one interval")
        if HealthRule.OTHER in self.fail_on:
            raise ValidationError("A module's own rules can only warn")
        self._check_inputs()

    def _check_inputs(self) -> None:
        """Every input has a default and a supported type; requirements name inputs."""
        for key, spec in self.input_properties().items():
            if "default" not in spec:
                raise ValidationError(f"Input {key} needs a default")
            if spec.get("type") not in INPUT_TYPES:
                raise ValidationError(f"Input {key} has an unsupported type")
        unknown = set(self.run_now_requires) - set(self.input_properties())
        if unknown:
            raise ValidationError("A manual-run requirement names an unknown input")


type JobHandler = Callable[..., Awaitable[JobResult | None]]


@dataclass(frozen=True, kw_only=True)
class JobBinding:
    """A module-contributed handler and its portable scheduling policy."""

    definition: JobDefinition
    handler: JobHandler


_DEFINITION_ATTRIBUTE = "__job_definition__"


def job[H: JobHandler](definition: JobDefinition) -> Callable[[H], H]:
    """Attach a job's policy to its handler without registering it anywhere.

    The handler keeps its own signature, so a default `progress` stays optional
    for the tests and helpers that call it directly.
    """

    def attach(handler: H) -> H:
        setattr(handler, _DEFINITION_ATTRIBUTE, definition)
        return handler

    return attach


def _binding_for(handler: JobHandler) -> JobBinding:
    definition = getattr(handler, _DEFINITION_ATTRIBUTE, None)
    if not isinstance(definition, JobDefinition):
        name = getattr(handler, "__name__", repr(handler))
        raise ValidationError(f"{name} is not decorated with @job")
    return JobBinding(definition=definition, handler=handler)


@dataclass(frozen=True, kw_only=True)
class JobContribution:
    """What one module adds to the job catalogue and the schedule source.

    Callables defer reading deployment settings until the catalogue is built.
    """

    bindings: Callable[[], list[JobBinding]]
    schedules: Callable[[], Mapping[str, str]] = field(default=dict)

    @classmethod
    def from_handlers(
        cls,
        *handlers: JobHandler,
        schedules: Callable[[], Mapping[str, str]] = dict,
    ) -> JobContribution:
        """Contribute `@job`-decorated handlers; each carries its own definition."""
        return cls(
            bindings=lambda: [_binding_for(handler) for handler in handlers],
            schedules=schedules,
        )
