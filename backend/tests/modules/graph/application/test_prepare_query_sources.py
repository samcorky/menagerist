"""prepare_query asks which sources are on only for a query about a source's picture."""

import uuid
from datetime import date

import pytest

from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.content_filter import ContentFilter

OWNER = uuid.UUID(int=1)
TODAY = date(2026, 12, 7)


class _Counting(InMemoryExternalConditions):
    def __init__(self) -> None:
        super().__init__()
        self.asked = 0

    async def enabled_sources(self) -> frozenset[str] | None:
        self.asked += 1
        return await super().enabled_sources()


def _repos(external: InMemoryExternalConditions | None) -> GraphRepos:
    return GraphRepos(
        nodes=InMemoryNodeRepository(external),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
        external=external,
    )


def _query(*children: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "where": {"op": "and", "children": list(children)}, "sort": []}


async def test_a_query_about_a_source_picture_carries_the_sources_that_are_on() -> None:
    """They are read once and kept with the prepared query."""
    external = _Counting()
    external.enable_sources(["films"])

    resolved, _ = await prepare_query(
        _repos(external),
        _query({"kind": "source_picture", "mode": "has"}),
        TODAY,
        scope=ContentFilter.of(OWNER),
    )

    assert resolved.source_providers == frozenset({"films"})
    assert external.asked == 1


async def test_any_other_query_does_not_ask_which_sources_are_on() -> None:
    """Searching by name or by media costs nothing extra."""
    external = _Counting()

    resolved, _ = await prepare_query(
        _repos(external),
        _query({"kind": "media", "mode": "has"}, {"kind": "favourite", "value": True}),
        TODAY,
        scope=ContentFilter.of(OWNER),
    )

    assert resolved.source_providers is None
    assert external.asked == 0


async def test_every_source_asks_only_for_the_ones_that_are_on() -> None:
    """A type left with none to ask for is not one that can be complete."""
    external = InMemoryExternalConditions()
    external.enable_sources(["films"])
    external.use_sources("film", ["films", "books"])
    external.use_sources("book", ["books"])
    repos = _repos(external)
    for slug in ("film", "book", "bare"):
        await repos.node_types.add(
            NodeType.create(owner_id=OWNER, slug=slug, label=slug)
        )
    every = {"kind": "source_link", "mode": "has", "every": True}

    resolved, _ = await prepare_query(
        repos, _query(every), TODAY, scope=ContentFilter.of(OWNER)
    )
    plain, _ = await prepare_query(
        repos,
        _query({"kind": "source_link", "mode": "has"}),
        TODAY,
        scope=ContentFilter.of(OWNER),
    )

    assert resolved.required_sources == {"film": frozenset({"films"})}
    assert plain.required_sources == {}


@pytest.mark.parametrize(
    "condition",
    [
        {"kind": "source_link"},
        {"kind": "source_link", "mode": "any"},
        {"kind": "source_link", "mode": "has", "every": "yes"},
        {"kind": "source_link", "mode": "has", "every": True, "in": ["a"]},
        {"kind": "source_link", "mode": "has", "in": []},
        {"kind": "source_link", "mode": "has", "in": "a"},
        {"kind": "source_link", "mode": "has", "in": [""]},
        {"kind": "source_link", "mode": "has", "in": [1]},
    ],
)
async def test_a_malformed_link_condition_is_refused(
    condition: dict[str, object],
) -> None:
    """Saying what is wrong."""
    with pytest.raises(InvalidQueryError):
        await prepare_query(
            _repos(None), _query(condition), TODAY, scope=ContentFilter.of(OWNER)
        )


@pytest.mark.parametrize("every", [False, True])
async def test_without_sources_no_item_is_linked(every: bool) -> None:
    """The condition matches nothing, and says it cannot be checked."""
    repos = _repos(None)
    await repos.nodes.add(Node.create(owner_id=OWNER, name="One"))
    scope = ContentFilter.of(OWNER)
    condition = {"kind": "source_link", "mode": "none", "every": every}

    resolved, warnings = await prepare_query(
        repos, _query(condition), TODAY, scope=scope
    )

    assert await repos.nodes.search_count(scope=scope, resolved=resolved) == 0
    assert [w.message for w in warnings] == ["That cannot be checked here."]
