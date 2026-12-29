"""The media-to-graph bridge: the address in one of an item's link fields."""

import uuid

import pytest

from app.entrypoints.api.shared.bridges.media_item_links import GraphItemLinks
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.modules.media.ports.item_links import ItemLink
from app.shared_kernel.content_filter import ContentFilter

ALICE = uuid.UUID(int=101)
A = ContentFilter.of(ALICE)
B = ContentFilter.of(uuid.UUID(int=102))
URL = "https://www.ti.com/lit/ds/symlink/na555.pdf"
SCHEMA = {
    "type": "object",
    "properties": {
        "datasheet": {"type": "string", "format": "uri", "title": "Datasheet"},
        "notes": {"type": "string", "title": "Notes"},
    },
}


@pytest.fixture
def repos() -> GraphRepos:
    """Empty in-memory graph repositories."""
    return GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )


async def _part(repos: GraphRepos, **attributes: object) -> Node:
    await repos.node_types.add(
        NodeType.create(
            owner_id=ALICE, slug="part", label="Part", attributes_schema=SCHEMA
        )
    )
    node = Node.create(
        owner_id=ALICE, name="NE555P", type="part", attributes=attributes
    )
    await repos.nodes.add(node)
    return node


async def test_a_link_field_gives_its_address_and_a_name(repos: GraphRepos) -> None:
    """Named by the item and the field's label."""
    node = await _part(repos, datasheet=f" {URL} ")

    link = await GraphItemLinks(repos).link(node.id, "datasheet", scope=A)

    assert link == ItemLink(url=URL, name="NE555P Datasheet")


async def test_only_a_web_address_in_a_link_field_of_theirs_is_read(
    repos: GraphRepos,
) -> None:
    """Another person, a text field, a missing field or no address give nothing."""
    node = await _part(repos, datasheet=URL, notes=URL)
    links = GraphItemLinks(repos)

    assert await links.link(node.id, "datasheet", scope=B) is None
    assert await links.link(node.id, "notes", scope=A) is None
    assert await links.link(node.id, "missing", scope=A) is None
    assert await links.link(uuid.uuid4(), "datasheet", scope=A) is None
    other = await _part(repos, datasheet="file:///etc/passwd")
    assert await links.link(other.id, "datasheet", scope=A) is None


async def test_an_item_s_own_link_field_counts(repos: GraphRepos) -> None:
    """A field added to just this item, with no type."""
    node = Node.create(
        owner_id=ALICE,
        name="Camera",
        attributes={"manual": URL},
        extra_schema={
            "type": "object",
            "properties": {
                "manual": {
                    "type": "string",
                    "x-menagerist": {"kind": "url"},
                }
            },
        },
    )
    await repos.nodes.add(node)

    link = await GraphItemLinks(repos).link(node.id, "manual", scope=A)

    assert link == ItemLink(url=URL, name="Camera manual")
