"""`@job` attaches a job's policy to its handler; `from_handlers` reads it back."""

from typing import TYPE_CHECKING

import pytest

from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.jobs import (
    MAX_RESULT_COUNTS,
    MAX_RESULT_MESSAGE,
    JobContribution,
    JobDefinition,
    JobResult,
    job,
)
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    from app.shared_kernel.progress import ProgressReporter

DEFINITION = JobDefinition(job_key="demo.tidy", title="Tidy", description="Tidies.")


@job(DEFINITION)
async def tidy(actor: Actor, progress: ProgressReporter = NULL_PROGRESS) -> None:
    """A decorated handler."""


async def undecorated(actor: Actor, progress: ProgressReporter) -> None:
    """A handler that forgot `@job`."""


def test_the_decorator_returns_the_same_callable() -> None:
    """Decoration registers nothing and does not wrap the handler."""
    assert tidy.__name__ == "tidy"


def test_from_handlers_binds_each_definition_to_its_handler() -> None:
    """The definition travels with the function it was written above."""
    [binding] = JobContribution.from_handlers(tidy).bindings()
    assert binding.definition is DEFINITION
    assert binding.handler is tidy


def test_from_handlers_keeps_the_schedules_it_is_given() -> None:
    """Schedules stay lazy because they depend on settings read at build time."""
    contribution = JobContribution.from_handlers(
        tidy, schedules=lambda: {"demo.schedule": "0 1 * * *"}
    )
    assert contribution.schedules() == {"demo.schedule": "0 1 * * *"}


def test_an_undecorated_handler_is_refused_clearly() -> None:
    """The mistake is named, not left to an AttributeError."""
    contribution = JobContribution.from_handlers(undecorated)
    with pytest.raises(ValidationError, match=r"undecorated.*@job"):
        contribution.bindings()


async def test_the_handler_still_runs() -> None:
    """A decorated handler is an ordinary coroutine function."""
    await tidy(SYSTEM_ACTOR)


def test_a_result_round_trips_and_stays_small() -> None:
    """A result survives storage and cannot grow without bound."""
    result = JobResult(message="Removed 2 items.", counts={"items": 2})
    assert JobResult.from_dict(result.to_dict()) == result
    with pytest.raises(ValidationError):
        JobResult(message="x" * (MAX_RESULT_MESSAGE + 1))
    with pytest.raises(ValidationError):
        JobResult(message="x", counts={str(n): n for n in range(MAX_RESULT_COUNTS + 1)})


def _inputs(**properties: dict[str, object]) -> dict[str, object]:
    return {"type": "object", "properties": properties}


def test_inputs_need_a_default_and_a_known_type() -> None:
    """Every input needs a default and a supported type."""
    with pytest.raises(ValidationError, match="needs a default"):
        JobDefinition(job_key="x", inputs=_inputs(a={"type": "boolean"}))
    with pytest.raises(ValidationError, match="unsupported type"):
        JobDefinition(job_key="x", inputs=_inputs(a={"type": "array", "default": []}))


def test_a_manual_run_requirement_must_name_an_input() -> None:
    """A requirement on a manual run must name a declared input."""
    with pytest.raises(ValidationError, match="unknown input"):
        JobDefinition(job_key="x", run_now_requires={"dry_run": True})


def test_arguments_take_the_declared_defaults_unless_given() -> None:
    """Arguments are the defaults, overridden by the values given."""
    job = JobDefinition(
        job_key="x",
        inputs=_inputs(
            dry_run={"type": "boolean", "default": False},
            days={"type": "number", "default": 30},
        ),
    )
    assert job.arguments_with_defaults({}) == {"dry_run": False, "days": 30}
    assert job.arguments_with_defaults({"days": 7}) == {"dry_run": False, "days": 7}
    assert JobDefinition(job_key="y").arguments_with_defaults({}) == {}


def test_a_stale_threshold_must_be_at_least_one_interval() -> None:
    """Zero intervals would flag a job the moment it finishes."""
    assert (
        JobDefinition(job_key="x", stale_after_intervals=1).stale_after_intervals == 1
    )
    with pytest.raises(ValidationError, match="at least one interval"):
        JobDefinition(job_key="x", stale_after_intervals=0)
