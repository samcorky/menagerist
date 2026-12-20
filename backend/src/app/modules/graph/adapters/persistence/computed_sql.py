"""A computed field's value as the JSONB a stored one would be, for the item query.

A search reads a field as JSONB (`attributes[key]`) and tests it by its kind. A
computed field has no stored value, so its expression is compiled (`expression_sql`)
and the result is written as the JSON a stored value of that type has: a number, a
text, a date as `YYYY-MM-DD`, a boolean, or `{value, currency}` for an amount. Every
comparison, empty test and ordering then works as it does for a stored field. A
missing result is NULL.
"""

from typing import TYPE_CHECKING, Any

from sqlalchemy import func, literal, null, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import case
from sqlalchemy.sql.elements import Grouping

from app.modules.graph.adapters.persistence.expression_sql import (
    Sql,
    compile_expression,
)
from app.modules.graph.adapters.persistence.models import NodeModel
from app.modules.graph.domain.expression import (
    ComputedFields,
    Related,
    ValueType,
    field_keys,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date

    from sqlalchemy.sql.elements import ColumnElement

type _Expr = ColumnElement[Any]


def computed_json(
    computed: ComputedFields,
    key: str,
    *,
    today: date,
    related: Callable[[Related], _Expr] | None = None,
) -> _Expr:
    """The JSONB of computed field `key` of an item.

    A field that is not defined, or that is part of a loop, reads as missing. `related`
    gives what a related step counts (see `related_sql`).
    """
    done: dict[str, _Expr] = {}

    def build(name: str, trail: tuple[str, ...]) -> _Expr:
        if name in done:
            return done[name]
        expression = computed.expressions.get(name)
        if expression is None or name in trail:
            return type_coerce(null(), JSONB)
        fields = {
            read: (kind, NodeModel.attributes[read])
            for read, kind in computed.fields.items()
            if read not in computed.computed
        }
        for read in field_keys(expression) & set(computed.computed):
            fields[read] = (computed.fields[read], build(read, (*trail, name)))
        value = _json(
            compile_expression(expression, fields=fields, today=today, related=related),
            computed.fields[name],
        )
        done[name] = value
        return value

    # Parenthesised: Postgres subscripts only a column or a bracketed expression.
    return Grouping(build(key, ()))


def _json(sql: Sql, kind: ValueType) -> _Expr:
    if kind is ValueType.MONEY:
        assert sql.currency is not None
        amount = func.jsonb_build_object(
            literal("value"), sql.value, literal("currency"), sql.currency
        )
        return type_coerce(case((sql.value.is_(None), null()), else_=amount), JSONB)
    return func.to_jsonb(sql.value, type_=JSONB)
