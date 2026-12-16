"""Items missing a field their type marks as required, on both adapters."""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=402)
TODAY = date(2026, 12, 15)
SCOPE = ContentFilter.of(OWNER)

_FILM = {
    "type": "object",
    "properties": {
        "director": {"type": "string", "x-menagerist": {"kind": "text"}},
        "year": {"type": "number", "x-menagerist": {"kind": "number"}},
    },
    "x-menagerist": {"required": ["director", "year"]},
}
_BOOK = {
    "type": "object",
    "properties": {"author": {"type": "string", "x-menagerist": {"kind": "text"}}},
}

# name, type, attributes
ITEMS: list[tuple[str, str | None, dict[str, Any]]] = [
    ("complete film", "film", {"director": "A. Hitch", "year": 1954}),
    ("no director", "film", {"year": 1960}),
    ("blank director", "film", {"director": "", "year": 1960}),
    ("no year", "film", {"director": "B. Wilder"}),
    ("bare book", "book", {}),
    ("untyped", None, {}),
]


def _missing(*, negate: bool = False) -> dict[str, Any]:
    leaf: dict[str, Any] = {"kind": "required", "mode": "missing"}
    if negate:
        leaf = {"op": "not", "children": [leaf]}
    return {"v": 1, "where": {"op": "and", "children": [leaf]}}


async def _seed(repos: GraphRepos, *, with_required: bool) -> None:
    await repos.node_types.add(
        NodeType.create(
            owner_id=OWNER,
            slug="film",
            label="Film",
            attributes_schema=_FILM
            if with_required
            else {**_FILM, "x-menagerist": {"required": []}},
        )
    )
    await repos.node_types.add(
        NodeType.create(
            owner_id=OWNER, slug="book", label="Book", attributes_schema=_BOOK
        )
    )
    for name, node_type, attributes in ITEMS:
        await repos.nodes.add(
            Node.create(
                owner_id=OWNER, name=name, type=node_type, attributes=attributes
            )
        )


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def seed(
    request: pytest.FixtureRequest,
) -> Callable[[bool], Awaitable[GraphRepos]]:
    """Seeds the same world on either adapter."""
    session = (
        None if request.param == "in_memory" else request.getfixturevalue("db_session")
    )

    async def build(with_required: bool) -> GraphRepos:
        if session is None:
            provider = InMemoryExternalConditions()
            repos = build_in_memory_graph_repos(external=provider, definitions=provider)
        else:
            repos = build_search_graph_repos(session)
        await _seed(repos, with_required=with_required)
        return repos

    return build


async def _names(repos: GraphRepos, raw: dict[str, Any]) -> set[str]:
    resolved, warnings = await prepare_query(repos, raw, TODAY, scope=SCOPE)
    assert warnings == []
    hits = await repos.nodes.search(
        scope=SCOPE, resolved=resolved, after=None, limit=100
    )
    return {hit.node.name for hit in hits}


async def test_items_missing_a_required_field_are_found(
    seed: Callable[[bool], Awaitable[GraphRepos]],
) -> None:
    """A missing or blank required value counts; other types do not."""
    repos = await seed(True)

    assert await _names(repos, _missing()) == {
        "no director",
        "blank director",
        "no year",
    }


async def test_items_with_every_required_field_are_found_by_negating(
    seed: Callable[[bool], Awaitable[GraphRepos]],
) -> None:
    """Not missing is everything else, including types with nothing required."""
    repos = await seed(True)

    assert await _names(repos, _missing(negate=True)) == {
        "complete film",
        "bare book",
        "untyped",
    }


async def test_nothing_is_missing_when_no_type_requires_anything(
    seed: Callable[[bool], Awaitable[GraphRepos]],
) -> None:
    """With no required field on any type the condition matches nothing."""
    repos = await seed(False)

    assert await _names(repos, _missing()) == set()
