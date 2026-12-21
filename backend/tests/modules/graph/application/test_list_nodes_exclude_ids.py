"""ListNodes with `exclude_ids`: items left out before the page is cut and counted."""

import uuid

import pytest

from app.modules.graph.adapters.persistence.in_memory_collection_members import (
    InMemoryCollectionMembers,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_nodes import ListNodes, ListNodesQuery, NodeSort
from app.modules.graph.domain.node import Node
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.paging import SortBy

OWNER = uuid.UUID(int=1)
AS_OWNER = Actor(id=OWNER, roles=frozenset({"member"}))


async def _world() -> tuple[ListNodes, dict[str, uuid.UUID]]:
    """Four items that all say "stamp"; the first two are the ones to leave out."""
    provider = InMemoryExternalConditions()
    repos = build_in_memory_graph_repos(external=provider, definitions=provider)
    ids: dict[str, uuid.UUID] = {}
    for name in ("Stamp one", "Stamp two", "Stamp three", "Stamp four"):
        node = Node.create(owner_id=OWNER, name=name, type="thing")
        await repos.nodes.add(node)
        ids[name] = node.id
    use_case = ListNodes(repos, InMemoryAccessGuard(), InMemoryCollectionMembers())
    return use_case, ids


async def test_left_out_items_do_not_use_up_the_limit_or_the_total() -> None:
    """Asking for two of four with two left out still gives two, from the rest."""
    use_case, ids = await _world()
    left_out = frozenset({ids["Stamp one"], ids["Stamp two"]})

    result = await use_case.handle(
        ListNodesQuery(q="stamp", limit=2, exclude_ids=left_out), AS_OWNER
    )

    assert {n.name for n in result.items} == {"Stamp three", "Stamp four"}
    assert result.total == 2


async def test_the_exact_count_leaves_them_out_too() -> None:
    """`count_exact` agrees with the list."""
    use_case, ids = await _world()
    query = ListNodesQuery(q="stamp", exclude_ids=frozenset({ids["Stamp one"]}))

    assert await use_case.count_exact(query, ContentFilter.of(OWNER)) == 3


async def test_no_text_is_needed_to_leave_items_out() -> None:
    """The engine answers a plain list too, so the filter is never ignored."""
    use_case, ids = await _world()

    result = await use_case.handle(
        ListNodesQuery(exclude_ids=frozenset(ids.values())), AS_OWNER
    )

    assert result.items == []


async def test_it_cannot_go_with_ids() -> None:
    """The plain list does not know the filter, so the combination is refused."""
    use_case, ids = await _world()
    query = ListNodesQuery(
        ids=frozenset(ids.values()), exclude_ids=frozenset({ids["Stamp one"]})
    )

    with pytest.raises(ValidationError, match="Leaving items out"):
        await use_case.handle(query, AS_OWNER)


async def test_it_cannot_go_with_a_sort_the_engine_lacks() -> None:
    """Sorting by type is not something the search engine does."""
    use_case, ids = await _world()
    query = ListNodesQuery(
        sort=NodeSort.TYPE,
        then_by=(SortBy(key=NodeSort.NAME),),
        exclude_ids=frozenset({ids["Stamp one"]}),
    )

    with pytest.raises(ValidationError, match="Leaving items out"):
        await use_case.handle(query, AS_OWNER)
