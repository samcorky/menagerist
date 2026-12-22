"""What a related step gives for an item held in memory.

The twin of `related_sql`: the same connections count, to the same number.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from app.modules.graph.domain.expression import RELATED_PLACES
from app.modules.graph.domain.expression_eval import read_value

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from app.modules.graph.adapters.persistence.query_env import Links
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.expression_functions import Value
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.query import RelationshipInfo
    from app.shared_kernel.content_filter import ContentFilter

_UNIT = Decimal(1).scaleb(-RELATED_PLACES)


def related_values(
    node: Node,
    steps: Iterable[Related],
    *,
    relationships: Mapping[str, RelationshipInfo],
    connected: Sequence[tuple[Edge, Node]] | None,
    filters: Mapping[Related, Callable[[Node], bool]] | None = None,
) -> dict[Related, Value | None]:
    """What each step gives for `node`, given its live connections to visible items.

    With no `connected` (nobody to count for) every step is missing. So is a step with
    a `where` that `filters` (whether a far item satisfies it) lacks.
    """
    found: dict[Related, Value | None] = {}
    for step in steps:
        info = relationships.get(step.relationship)
        narrowed = None if filters is None else filters.get(step)
        if connected is None or (step.where is not None and narrowed is None):
            found[step] = None
            continue
        counted = (
            []
            if info is None
            else [
                (edge, far)
                for edge, far in connected
                if info.counts(
                    edge.type,
                    step.direction,
                    at_source=edge.source_id == node.id,
                    at_target=edge.target_id == node.id,
                )
                and (narrowed is None or narrowed(far))
            ]
        )
        found[step] = _gather(step, counted)
    return found


def _gather(step: Related, counted: Sequence[tuple[Edge, Node]]) -> Value | None:
    """The step's value over the connections it counts."""
    if step.function == "count":
        return Decimal(len(counted))
    assert step.result is not None
    values = [
        value
        for edge, far in counted
        if (
            value := read_value(
                step.result,
                (edge if step.on == "connection" else far).attributes.get(
                    step.key or ""
                ),
            )
        )
        is not None
    ]
    if not values:
        return None
    if step.function == "min":
        return min(values)  # type: ignore[type-var]
    if step.function == "max":
        return max(values)  # type: ignore[type-var]
    total = sum((v for v in values if isinstance(v, Decimal)), Decimal(0))
    if step.function == "sum":
        return total
    return (total / len(values)).quantize(_UNIT, rounding=ROUND_HALF_UP)


def connections_of(
    node: Node, links: Links | None, scope: ContentFilter | None
) -> list[tuple[Edge, Node]] | None:
    """The live connections of `node` the viewer can see, or None with no viewer."""
    if links is None or scope is None:
        return None
    return links.connected(node.id, scope)
