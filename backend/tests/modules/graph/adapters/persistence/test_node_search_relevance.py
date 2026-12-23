"""Sorting by relevance gives the shared contract's answers from both adapters."""

import json
import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.application.query_resolution import resolve_fields
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import Cursor, ResolvedQuery, parse_query
from app.platform.shared_data import shared_data_path
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.domain.query import SearchHit
    from app.modules.graph.ports.node_repository import NodeRepository

OWNER = uuid.UUID(int=302)
CONTRACT = json.loads(
    shared_data_path("contracts/search-relevance.json").read_text("utf-8")
)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> NodeRepository:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        return InMemoryNodeRepository()
    return SqlAlchemyNodeRepository(request.getfixturevalue("db_session"))


async def _add(repo: NodeRepository, name: str, description: str | None = None) -> Node:
    node = Node.create(owner_id=OWNER, name=name, description=description)
    await repo.add(node)
    return node


async def _search(
    repo: NodeRepository,
    q: str,
    *,
    direction: str | None = None,
    limit: int = 50,
    after: Cursor | None = None,
) -> list[SearchHit]:
    key: dict[str, Any] = {"by": "relevance", "q": q}
    if direction is not None:
        key["dir"] = direction
    query = parse_query({"v": 1, "where": None, "sort": [key]})
    resolution = resolve_fields(query, {})
    resolved = ResolvedQuery(
        query=query,
        field_kinds=resolution.kinds,
        search_exclusions={},
        today=date(2026, 12, 22),
        stale=resolution.stale,
    )
    return await repo.search(
        scope=ContentFilter.of(OWNER), resolved=resolved, after=after, limit=limit
    )


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda c: c["name"])
async def test_the_sort_value_agrees_with_the_contract(
    repository: NodeRepository, case: dict[str, Any]
) -> None:
    """Each case sorts with the score the contract gives, or `elsewhere` for none."""
    await _add(repository, case["title"], case["description"])

    hits = await _search(repository, case["query"])

    assert [hit.sort_values for hit in hits] == [
        (case["score"] or CONTRACT["elsewhere"],)
    ]


async def test_the_best_match_comes_first_and_ties_keep_id_order(
    repository: NodeRepository,
) -> None:
    """Exact, then starts with, then a word, then inside a word, then description."""
    inside = await _add(repository, "Telefilm")
    description = await _add(repository, "Notes", "A film about things")
    exact = await _add(repository, "Film")
    word = await _add(repository, "Short film")
    prefix = await _add(repository, "Filmography")
    other_word = await _add(repository, "Another film")
    elsewhere = await _add(repository, "Nothing")

    hits = await _search(repository, "film")

    assert [hit.node.id for hit in hits] == [
        exact.id,
        prefix.id,
        *sorted([word.id, other_word.id]),
        inside.id,
        description.id,
        elsewhere.id,
    ]


async def test_worst_first_reverses_it(repository: NodeRepository) -> None:
    """Ascending puts the weakest match first."""
    exact = await _add(repository, "Film")
    inside = await _add(repository, "Telefilm")

    hits = await _search(repository, "film", direction="asc")

    assert [hit.node.id for hit in hits] == [inside.id, exact.id]


async def test_pages_continue_without_skipping_or_repeating(
    repository: NodeRepository,
) -> None:
    """A cursor carries the score, so pages join up across tiers and ties."""
    for name in ("Film", "Filmography", "Filmmaker", "Short film", "Telefilm", "Other"):
        await _add(repository, name)

    seen: list[uuid.UUID] = []
    after: Cursor | None = None
    while True:
        page = await _search(repository, "film", limit=2, after=after)
        if not page:
            break
        seen.extend(hit.node.id for hit in page)
        last = page[-1]
        after = Cursor(sort_values=last.sort_values, id=last.node.id)

    everything = await _search(repository, "film")
    assert seen == [hit.node.id for hit in everything]
    assert len(set(seen)) == 6
