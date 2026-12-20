"""Read a type's computed fields from its schema."""

from typing import Any

from app.modules.graph.application.schema_meta import (
    COMPUTED,
    archived_keys,
    property_value_type,
)
from app.modules.graph.domain.expression import (
    ComputedFields,
    Expression,
    InvalidExpressionError,
    check_types,
    parse_expression,
)
from app.modules.graph.domain.expression_functions import SIGNATURES


def computed_fields(schema: dict[str, Any] | None) -> ComputedFields:
    """Return the computed fields of `schema` and what they can read.

    A stored definition that no longer fits the type is left out of `expressions`
    rather than refused, so one stale field never hides the others.
    """
    properties = (schema or {}).get("properties")
    if not isinstance(properties, dict):
        return ComputedFields(fields={}, computed=(), expressions={})
    hidden = archived_keys(schema or {})
    computed = tuple(
        key
        for key, prop in properties.items()
        if key not in hidden and _is_computed(prop)
    )
    fields = {
        key: kind
        for key, prop in properties.items()
        if (kind := property_value_type(prop)) is not None
    }
    expressions: dict[str, Expression] = {}
    for key in computed:
        try:
            expression = parse_expression(properties[key]["x-menagerist"]["expression"])
            check_types(expression, fields=fields, functions=SIGNATURES)
        except InvalidExpressionError, KeyError:
            continue
        expressions[key] = expression
    return ComputedFields(fields=fields, computed=computed, expressions=expressions)


def _is_computed(prop: object) -> bool:
    meta = prop.get("x-menagerist") if isinstance(prop, dict) else None
    return isinstance(meta, dict) and meta.get("kind") == COMPUTED
