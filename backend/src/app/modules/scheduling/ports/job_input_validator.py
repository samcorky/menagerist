"""JobInputValidator driven port: check a manual run's chosen inputs."""

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping


class JobInputValidator(Protocol):
    """Check values against a job's declared inputs, the way item fields are checked."""

    def validate(self, schema: Mapping[str, Any], values: Mapping[str, Any]) -> None:
        """Raise a validation error naming each value that does not fit."""
        ...
