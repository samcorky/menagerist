"""Each item's type and its parent's, read together through the graph."""

import uuid

from app.entrypoints.api.shared.bridges.graph_item_types import GraphItemTypes
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.content_filter import ContentFilter

ME = uuid.uuid4()


async def test_lineages_give_each_items_type_then_its_parent() -> None:
    """An item with no type, or one whose type is gone, is left out."""
    repos = build_in_memory_graph_repos()
    media = NodeType.create(owner_id=ME, slug="media", label="Media")
    record = NodeType.create(owner_id=ME, slug="record", label="Record", parent="media")
    await repos.node_types.add(media)
    await repos.node_types.add(record)
    nodes = [
        Node.create(owner_id=ME, name="A", type="record"),
        Node.create(owner_id=ME, name="B", type="record"),
        Node.create(owner_id=ME, name="C", type="media"),
        Node.create(owner_id=ME, name="D", type="gone"),
        Node.create(owner_id=ME, name="E", type=None),
    ]
    for node in nodes:
        await repos.nodes.add(node)

    found = await GraphItemTypes(repos).lineages(
        [node.id for node in nodes], scope=ContentFilter.of(ME)
    )

    a, b, c = nodes[:3]
    assert found == {
        a.id: (record.id, media.id),
        b.id: (record.id, media.id),
        c.id: (media.id,),
    }
