"""What a related step gives for an item held in memory.

The twin of `related_sql`: the same connections count, to the same number.
"""

from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from app.modules.graph.adapters.persistence.query_env import Links
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.query import RelationshipInfo
    from app.shared_kernel.content_filter import ContentFilter


def related_values(
    node: Node,
    steps: Iterable[Related],
    *,
    relationships: Mapping[str, RelationshipInfo],
    connected: Sequence[tuple[Edge, Node]] | None,
) -> dict[Related, Decimal | None]:
    """What each step gives for `node`, given its live connections to visible items.

    With no `connected` (nobody to count for) every step is missing.
    """
    found: dict[Related, Decimal | None] = {}
    for step in steps:
        if connected is None:
            found[step] = None
            continue
        info = relationships.get(step.relationship)
        found[step] = Decimal(
            0
            if info is None
            else sum(
                info.counts(
                    edge.type,
                    step.direction,
                    at_source=edge.source_id == node.id,
                    at_target=edge.target_id == node.id,
                )
                for edge, _far in connected
            )
        )
    return found


def connections_of(
    node: Node, links: Links | None, scope: ContentFilter | None
) -> list[tuple[Edge, Node]] | None:
    """The live connections of `node` the viewer can see, or None with no viewer."""
    if links is None or scope is None:
        return None
    return links.connected(node.id, scope)
