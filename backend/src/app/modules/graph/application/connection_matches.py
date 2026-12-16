"""Which connection held the text a search found an item by."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.shared_kernel.paging import PageRequest
from app.shared_kernel.text import fold

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable

    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

# How many of an item's connections are read to say which one held the text.
CONNECTIONS_READ = 50


@dataclass(frozen=True)
class ConnectionMatch:
    """The connection that held the text: the item at its other end, and the text."""

    item: str
    text: str


def scalars(value: object) -> list[str]:
    """Every text and number inside a field value, in order; never keys or booleans."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, int | float):
        return [str(value)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in scalars(item)]
    if isinstance(value, list):
        return [text for item in value for text in scalars(item)]
    return []


async def find_connection_matches(
    repos: GraphRepos, scope: ContentFilter, nodes: Iterable[Node], query: str
) -> dict[uuid.UUID, ConnectionMatch]:
    """Say which connection held `query`, for each item its own words do not explain.

    An item whose name, description or field values hold the text needs no reason, so
    it is left out, as is one none of whose first connections hold it.
    """
    needle = fold(query.strip())
    found: dict[uuid.UUID, ConnectionMatch] = {}
    if not needle:
        return found
    for node in nodes:
        own = (node.name, node.description, *scalars(node.attributes))
        if any(needle in fold(text) for text in own if text):
            continue
        page = await repos.edges.page_for_node(
            node.id, scope=scope, page=PageRequest(limit=CONNECTIONS_READ)
        )
        for edge in page.items:
            text = next(
                (t for t in scalars(edge.attributes) if needle in fold(t)), None
            )
            if text is None:
                continue
            other_id = edge.target_id if edge.source_id == node.id else edge.source_id
            other = await repos.nodes.get(other_id, scope=scope)
            if other is not None:
                found[node.id] = ConnectionMatch(item=other.name, text=text)
                break
    return found
