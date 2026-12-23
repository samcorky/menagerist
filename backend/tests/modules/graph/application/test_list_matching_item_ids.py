import uuid
from datetime import date
from typing import Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_matching_item_ids import (
    ListMatchingItemIds,
    ListMatchingItemIdsQuery,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

OWNER = uuid.UUID(int=1)


async def _setup(count: int) -> tuple[ListMatchingItemIds, list[uuid.UUID]]:
    repos = build_in_memory_graph_repos()
    made: list[uuid.UUID] = []
    for index in range(count):
        node = Node.create(owner_id=OWNER, name=f"Film {index:04}")
        await repos.nodes.add(node)
        made.append(node.id)
    use_case = ListMatchingItemIds(
        repos, InMemoryAccessGuard(), today=lambda: date(2026, 10, 14)
    )
    return use_case, made


def _everything(**extra: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"v": 1, "where": None, "sort": [{"by": "name"}], **extra}


async def test_returns_every_match_in_the_querys_order_across_pages() -> None:
    """More matches than one page holds are all returned, in order, none twice."""
    use_case, made = await _setup(1203)

    ids = await use_case.handle(
        ListMatchingItemIdsQuery(query=_everything()), SYSTEM_ACTOR
    )

    assert ids == made


async def test_a_condition_narrows_what_is_returned() -> None:
    """Only the items the condition matches come back."""
    use_case, _ = await _setup(5)
    where = {
        "op": "and",
        "children": [{"kind": "text", "q": "Film 0003"}],
    }

    ids = await use_case.handle(
        ListMatchingItemIdsQuery(query=_everything(where=where)), SYSTEM_ACTOR
    )

    assert len(ids) == 1


async def test_a_malformed_query_is_refused() -> None:
    """The query is checked as a search checks it."""
    use_case, _ = await _setup(1)

    with pytest.raises(InvalidQueryError):
        await use_case.handle(ListMatchingItemIdsQuery(query={"v": 9}), SYSTEM_ACTOR)
