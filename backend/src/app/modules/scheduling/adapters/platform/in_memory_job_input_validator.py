"""First-class in-memory job input validation, without the item-field engine."""

from typing import TYPE_CHECKING, Any

from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from collections.abc import Mapping

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
}


class InMemoryJobInputValidator:
    """Reject unknown inputs and values of the wrong type."""

    def validate(self, schema: Mapping[str, Any], values: Mapping[str, Any]) -> None:
        """Check each given value against its declared type."""
        properties = schema.get("properties", {})
        for key, value in values.items():
            spec = properties.get(key)
            if spec is None:
                raise ValidationError(f"{key} is not an input of this job")
            allowed = _TYPES[spec["type"]]
            if isinstance(value, bool) and spec["type"] != "boolean":
                raise ValidationError(f"{key} must be a {spec['type']}")
            if not isinstance(value, allowed):
                raise ValidationError(f"{key} must be a {spec['type']}")
