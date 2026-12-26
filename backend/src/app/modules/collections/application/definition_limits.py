from typing import TYPE_CHECKING, Any

from app.modules.collections.domain.errors import InvalidDefinitionError
from app.shared_kernel.stored_query_limits import stored_query_problem

if TYPE_CHECKING:
    from collections.abc import Mapping


def ensure_definition_within_limits(definition: Mapping[str, Any]) -> None:
    """Refuse a definition that could not be stored or returned safely.

    Runs before the checker; the grammar is the checker's job.

    Raises:
        InvalidDefinitionError: If `stored_query_problem` finds one.
    """
    problem = stored_query_problem(definition)
    if problem is not None:
        raise InvalidDefinitionError(problem)
