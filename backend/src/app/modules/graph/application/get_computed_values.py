import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application.computed_fields import computed_fields
from app.modules.graph.application.parent_type import resolve_effective_schema
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import (
    related_relationships,
    related_wheres,
    utc_today,
)
from app.modules.graph.application.schema_meta import highlights_computed
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.expression import (
    ComputedFields,
    Related,
    ValueType,
    field_keys,
    related_steps,
)
from app.modules.graph.domain.expression_eval import evaluate, read_value
from app.modules.graph.domain.expression_functions import FUNCTIONS, Value
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import date

    from app.modules.graph.domain.node import Node
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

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
    """Return what each live computed field of `schema` gives for `attributes`."""
    return compute_for(computed_fields(schema), attributes, today)


def compute_for(
    fields: ComputedFields,
    attributes: dict[str, Any],
    today: date,
    related: Mapping[Related, Value | None] | None = None,
) -> list[ComputedValue]:
    """Return what each computed field gives for `attributes`.

    `related` is what each related step gives for the item (see `Related`).

    A field is worked out after the ones it reads. A stored definition that no longer
    fits the type gives a missing value, not an error.
    """
    computed = set(fields.computed)
    values: dict[str, Value | None] = {
        key: read_value(kind, attributes.get(key))
        for key, kind in fields.fields.items()
        if key not in computed
    }
    done: dict[str, ComputedValue] = {}

    def work_out(key: str, trail: tuple[str, ...]) -> ComputedValue:
        if key in done:
            return done[key]
        kind = fields.fields.get(key, ValueType.TEXT)
        expression = fields.expressions.get(key)
        if expression is None:
            return done.setdefault(key, ComputedValue(key=key, type=kind, value=None))
        for read in sorted(field_keys(expression) & computed):
            if read in trail or read == key:
                return done.setdefault(
                    key, ComputedValue(key=key, type=kind, value=None)
                )
            values[read] = work_out(read, (*trail, key)).value
        outcome = evaluate(
            expression,
            values=values,
            today=today,
            functions=FUNCTIONS,
            approximate={k for k, v in done.items() if v.approximate},
            related=related,
        )
        return done.setdefault(
            key,
            ComputedValue(
                key=key, type=kind, value=outcome.value, approximate=outcome.approximate
            ),
        )

    return [work_out(key, ()) for key in fields.computed]


async def related_for(
    repos: GraphRepos,
    nodes: Sequence[Node],
    fields: ComputedFields,
    *,
    scope: ContentFilter,
    today: date,
) -> dict[uuid.UUID, dict[Related, Value | None]]:
    """What each related step of `fields` gives for each of `nodes`, in one query.

    Empty when the fields read nothing from connections.
    """
    steps = {
        step
        for expression in fields.expressions.values()
        for step in related_steps(expression)
    }
    if not steps or not nodes:
        return {}
    return await repos.nodes.related_values(
        nodes,
        steps,
        scope=scope,
        relationships=await related_relationships(repos, [fields], scope),
        wheres=await related_wheres(repos, [fields], today, scope),
    )


async def computed_for_cards(
    repos: GraphRepos,
    nodes: Sequence[Node],
    *,
    scope: ContentFilter,
    today: date,
) -> dict[uuid.UUID, list[ComputedValue]]:
    """The computed fields of the items whose cards show one, by item id.

    A card shows a computed field its type highlights, or reads one through a
    highlighted progress field. For the items of such a type the values are worked out
    together, one query per type, so a page costs the same however many items it has;
    the items of any other type are left out.
    """
    by_type: dict[str, list[Node]] = {}
    for node in nodes:
        if node.type is not None:
            by_type.setdefault(node.type, []).append(node)
    found: dict[uuid.UUID, list[ComputedValue]] = {}
    for slug, members in by_type.items():
        node_type = await repos.node_types.get_by_slug(slug, scope=scope)
        if node_type is None:
            continue
        schema = await resolve_effective_schema(repos, node_type, scope=scope)
        if not highlights_computed(schema or {}):
            continue
        fields = computed_fields(schema)
        related = await related_for(repos, members, fields, scope=scope, today=today)
        for node in members:
            found[node.id] = compute_for(
                fields, node.attributes, today, related.get(node.id)
            )
    return found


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
        fields = computed_fields(schema)
        related = await related_for(
            self._repos, [node], fields, scope=scope, today=self._today()
        )
        return compute_for(fields, node.attributes, self._today(), related.get(node.id))
