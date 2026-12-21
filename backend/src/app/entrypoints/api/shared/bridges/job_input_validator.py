"""Check a manual job run's inputs the way an item's fields are checked."""

from typing import TYPE_CHECKING, Any

from app.modules.graph.application._validate_attributes import validate_attributes

if TYPE_CHECKING:
    from collections.abc import Mapping


class GraphJobInputValidator:
    """Reuse the attributes validation, so inputs fail with per-field paths."""

    def validate(self, schema: Mapping[str, Any], values: Mapping[str, Any]) -> None:
        """Raise `InvalidAttributesError` naming each value that does not fit.

        A job's options are exactly its declared inputs, so an unknown name is refused.
        """
        validate_attributes({**schema, "additionalProperties": False}, dict(values))
