import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application.parent_type import resolve_effective_schema
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import utc_today
from app.modules.graph.application.schema_meta import (
    COMPUTED,
    archived_keys,
    property_value_type,
)
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.expression import (
    InvalidExpressionError,
    ValueType,
    check_types,
    field_keys,
    parse_expression,
)
from app.modules.graph.domain.expression_eval import evaluate, read_value
from app.modules.graph.domain.expression_functions import FUNCTIONS, SIGNATURES, Value
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date

    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class GetComputedValuesQuery:
    """Request for the computed fields of one item."""

    node_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class ComputedValue:
    """What one computed field gives for an item; `value` is None when missing."""

    key: str
    type: ValueType
    value: Value | None
    approximate: bool = False


def compute_values(
    schema: dict[str, Any] | None, attributes: dict[str, Any], today: date
) -> list[ComputedValue]:
    """Return what each live computed field of `schema` gives for `attributes`.

    A field is worked out after the ones it reads. A stored definition that no longer
    fits the type (a field it read has gone) gives a missing value, not an error, so
    one stale field never hides the others.
    """
    properties = (schema or {}).get("properties")
    if not isinstance(properties, dict):
        return []
    hidden = archived_keys(schema or {})
    computed = {
        key
        for key, prop in properties.items()
        if key not in hidden and _is_computed(prop)
    }
    fields = {
        key: kind
        for key, prop in properties.items()
        if (kind := property_value_type(prop)) is not None
    }
    values: dict[str, Value | None] = {
        key: read_value(kind, attributes.get(key))
        for key, kind in fields.items()
        if key not in computed
    }
    done: dict[str, ComputedValue] = {}

    def work_out(key: str, trail: tuple[str, ...]) -> ComputedValue:
        if key in done:
            return done[key]
        kind = fields.get(key, ValueType.TEXT)
        missing = ComputedValue(key=key, type=kind, value=None)
        try:
            expression = parse_expression(properties[key]["x-menagerist"]["expression"])
            check_types(expression, fields=fields, functions=SIGNATURES)
        except InvalidExpressionError, KeyError:
            return done.setdefault(key, missing)
        for read in sorted(field_keys(expression) & computed):
            if read in trail or read == key:
                return done.setdefault(key, missing)
            values[read] = work_out(read, (*trail, key)).value
        outcome = evaluate(
            expression,
            values=values,
            today=today,
            functions=FUNCTIONS,
            approximate={k for k, v in done.items() if v.approximate},
        )
        return done.setdefault(
            key,
            ComputedValue(
                key=key, type=kind, value=outcome.value, approximate=outcome.approximate
            ),
        )

    return [work_out(key, ()) for key in properties if key in computed]


def _is_computed(prop: object) -> bool:
    meta = prop.get("x-menagerist") if isinstance(prop, dict) else None
    return isinstance(meta, dict) and meta.get("kind") == COMPUTED


class GetComputedValues(
    QueryHandler[GraphRepos, GetComputedValuesQuery, list[ComputedValue]]
):
    """Work out an item's computed fields, as of the viewer's today."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
    ) -> None:
        super().__init__(repos, guard)
        self._today = today

    async def _handle(
        self, query: GetComputedValuesQuery, actor: Actor
    ) -> list[ComputedValue]:
        """Return the item's computed fields, raising if the item is missing."""
        scope = self.scope(actor)
        node = await self._repos.nodes.get(query.node_id, scope=scope)
        if node is None:
            raise NodeNotFoundError(f"Node {query.node_id} not found")
        self._guard.assert_can_view(actor, node.owner_id)
        if node.type is None:
            return []
        node_type = await self._repos.node_types.get_by_slug(node.type, scope=scope)
        if node_type is None:
            return []
        schema = await resolve_effective_schema(self._repos, node_type, scope=scope)
        logger.debug("computed values worked out", node_id=query.node_id)
        return compute_values(schema, node.attributes, self._today())
