import uuid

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
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_edges import ListEdges, ListEdgesQuery
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR


def _make_repos(edges: InMemoryEdgeRepository) -> GraphRepos:
    return GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=edges,
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )


async def test_list_edges_returns_all_edges() -> None:
    """ListEdges without node_id returns every edge."""
    edges = InMemoryEdgeRepository()
    items = [
        Edge.create(
            owner_id=uuid.UUID(int=1),
            source_id=uuid.uuid4(),
            target_id=uuid.uuid4(),
            type="owns",
        )
        for _ in range(3)
    ]
    for edge in items:
        await edges.add(edge)
    use_case = ListEdges(_make_repos(edges), InMemoryAccessGuard())

    result = (await use_case.handle(ListEdgesQuery(), SYSTEM_ACTOR)).items

    assert result == sorted(items, key=lambda e: e.id)


async def test_list_edges_filters_by_node_id() -> None:
    """ListEdges with node_id delegates to list_for_node."""
    edges = InMemoryEdgeRepository()
    node_id = uuid.uuid4()
    touching = Edge.create(
        owner_id=uuid.UUID(int=1),
        source_id=node_id,
        target_id=uuid.uuid4(),
        type="owns",
    )
    unrelated = Edge.create(
        owner_id=uuid.UUID(int=1),
        source_id=uuid.uuid4(),
        target_id=uuid.uuid4(),
        type="owns",
    )
    await edges.add(touching)
    await edges.add(unrelated)
    use_case = ListEdges(_make_repos(edges), InMemoryAccessGuard())

    result = (
        await use_case.handle(ListEdgesQuery(node_id=node_id), SYSTEM_ACTOR)
    ).items

    assert result == [touching]


async def _three_edges() -> tuple[InMemoryEdgeRepository, Edge, Edge, Edge]:
    edges = InMemoryEdgeRepository()
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    owner = uuid.UUID(int=1)
    signed = Edge.create(owner_id=owner, source_id=a, target_id=b, type="signed-by")
    also = Edge.create(owner_id=owner, source_id=c, target_id=b, type="signed-by")
    bought = Edge.create(owner_id=owner, source_id=a, target_id=c, type="bought-from")
    for edge in (signed, also, bought):
        await edges.add(edge)
    return edges, signed, also, bought


async def test_list_edges_keeps_one_type() -> None:
    """Only the connections of the type asked for are listed."""
    edges, signed, also, _bought = await _three_edges()
    use_case = ListEdges(_make_repos(edges), InMemoryAccessGuard())

    result = (
        await use_case.handle(ListEdgesQuery(type_slug="signed-by"), SYSTEM_ACTOR)
    ).items

    assert sorted(result, key=lambda e: e.id) == sorted(
        [signed, also], key=lambda e: e.id
    )


async def test_list_edges_keeps_one_end() -> None:
    """A source or a target item narrows the list, and they combine with the type."""
    edges, signed, _also, bought = await _three_edges()
    use_case = ListEdges(_make_repos(edges), InMemoryAccessGuard())

    from_a = await use_case.handle(
        ListEdgesQuery(source_id=signed.source_id), SYSTEM_ACTOR
    )
    to_b_signed = await use_case.handle(
        ListEdgesQuery(target_id=signed.target_id, type_slug="signed-by"), SYSTEM_ACTOR
    )
    at_c_bought = await use_case.handle(
        ListEdgesQuery(node_id=bought.target_id, type_slug="bought-from"), SYSTEM_ACTOR
    )

    assert {e.id for e in from_a.items} == {signed.id, bought.id}
    assert len(to_b_signed.items) == 2
    assert [e.id for e in at_c_bought.items] == [bought.id]


async def test_list_edges_searches_type_details_and_end_names() -> None:
    """Text finds a connection by its type, its details or the name of either end."""
    repos = build_in_memory_graph_repos()
    owner = uuid.UUID(int=1)
    book = Node.create(owner_id=owner, name="Matilda")
    author = Node.create(owner_id=owner, name="Roald Dahl")
    shop = Node.create(owner_id=owner, name="Café Corner")
    for node in (book, author, shop):
        await repos.nodes.add(node)
    signed = Edge.create(
        owner_id=owner,
        source_id=book.id,
        target_id=author.id,
        type="signed-by",
        attributes={"note": {"where": "Book fair"}, "price": 12.5},
    )
    bought = Edge.create(
        owner_id=owner, source_id=book.id, target_id=shop.id, type="bought-from"
    )
    await repos.edges.add(signed)
    await repos.edges.add(bought)
    use_case = ListEdges(repos, InMemoryAccessGuard())

    async def found(text: str) -> set[uuid.UUID]:
        page = await use_case.handle(ListEdgesQuery(q=text), SYSTEM_ACTOR)
        return {edge.id for edge in page.items}

    assert await found("signed") == {signed.id}
    assert await found("fair") == {signed.id}
    assert await found("12.5") == {signed.id}
    assert await found("DAHL") == {signed.id}
    assert await found("cafe") == {bought.id}
    assert await found("matilda") == {signed.id, bought.id}
    assert await found("nothing like it") == set()
