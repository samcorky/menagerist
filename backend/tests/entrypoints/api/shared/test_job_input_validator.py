"""A manual run's inputs are checked like an item's fields, as the twin does."""

import pytest

from app.entrypoints.api.shared.bridges.job_input_validator import (
    GraphJobInputValidator,
)
from app.modules.scheduling.adapters.platform.in_memory_job_input_validator import (
    InMemoryJobInputValidator,
)
from app.shared_kernel.errors import ValidationError

SCHEMA = {
    "type": "object",
    "properties": {
        "dry_run": {"type": "boolean", "default": False},
        "days": {"type": "number", "multipleOf": 1, "minimum": 0, "default": 0},
        "label": {"type": "string", "default": ""},
        "ratio": {"type": "number", "default": 1.5},
    },
}


@pytest.fixture(params=[GraphJobInputValidator, InMemoryJobInputValidator])
def validator(
    request: pytest.FixtureRequest,
) -> GraphJobInputValidator | InMemoryJobInputValidator:
    """Both implementations answer the same cases."""
    return request.param()  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "values",
    [{}, {"dry_run": True}, {"days": 7, "label": "x", "ratio": 2}, {"ratio": 0.5}],
)
def test_values_that_fit_are_accepted(
    validator: GraphJobInputValidator | InMemoryJobInputValidator,
    values: dict[str, object],
) -> None:
    """Nothing is raised for a value of the declared type."""
    validator.validate(SCHEMA, values)


@pytest.mark.parametrize(
    "values",
    [{"dry_run": "yes"}, {"days": "7"}, {"label": 3}, {"dry_run": 1}],
)
def test_values_of_the_wrong_type_are_refused(
    validator: GraphJobInputValidator | InMemoryJobInputValidator,
    values: dict[str, object],
) -> None:
    """A wrong type is a validation error."""
    with pytest.raises(ValidationError):
        validator.validate(SCHEMA, values)


@pytest.mark.parametrize("days", [-1, 1.5])
def test_the_item_validator_also_checks_ranges_and_whole_numbers(
    days: float,
) -> None:
    """The shared validation brings bounds, such as a whole, non-negative age."""
    with pytest.raises(ValidationError):
        GraphJobInputValidator().validate(SCHEMA, {"days": days})


def test_an_input_the_job_does_not_declare_is_refused(
    validator: GraphJobInputValidator | InMemoryJobInputValidator,
) -> None:
    """A run's options are exactly the job's declared inputs."""
    with pytest.raises(ValidationError):
        validator.validate(SCHEMA, {"other": 1})
