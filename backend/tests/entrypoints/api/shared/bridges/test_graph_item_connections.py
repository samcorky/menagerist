"""Which items an item is connected to, read through the graph."""

import uuid
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.bridges import graph_item_connections
from app.entrypoints.api.shared.bridges.graph_item_connections import (
    GraphItemConnections,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    import pytest

ME = uuid.uuid4()
SCOPE = ContentFilter.of(ME)


async def _node(repos: object) -> Node:
    node = Node.create(owner_id=ME, name="N", type=None)
    await repos.nodes.add(node)  # type: ignore[attr-defined]
    return node


async def test_it_gives_the_items_connected_in_either_direction() -> None:
    """A connection counts from whichever end it is read; others are left out."""
    repos = build_in_memory_graph_repos()
    film, out, into, apart = [await _node(repos) for _ in range(4)]
    for source, target in ((film, out), (into, film)):
        await repos.edges.add(
            Edge.create(
                owner_id=ME, source_id=source.id, target_id=target.id, type="knows"
            )
        )

    found = await GraphItemConnections(repos).connected(
        film.id, [out.id, into.id, apart.id], scope=SCOPE
    )

    assert found == {out.id, into.id}


async def test_it_reads_on_past_one_page_until_all_are_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With many connections, the later pages are read too, and it stops once done."""
    monkeypatch.setattr(graph_item_connections, "_PAGE", 2)
    repos = build_in_memory_graph_repos()
    film = await _node(repos)
    others = [await _node(repos) for _ in range(5)]
    for other in others:
        await repos.edges.add(
            Edge.create(
                owner_id=ME, source_id=film.id, target_id=other.id, type="knows"
            )
        )

    last = others[-1].id
    found = await GraphItemConnections(repos).connected(
        film.id, [others[0].id, last, uuid.uuid4()], scope=SCOPE
    )

    assert found == {others[0].id, last}
