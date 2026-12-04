"""A connection type's name covers its subtypes, on both adapters."""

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
from app.modules.graph.application.aggregate_nodes import (
    AggregateNodes,
    AggregateNodesQuery,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

ALICE = uuid.UUID(int=311)
TODAY = date(2026, 12, 4)
NAMES = ("gran", "mum", "kid", "dad", "friend", "alone")
IDS = {name: uuid.UUID(int=0x6000 + i) for i, name in enumerate(NAMES)}

# slug -> (directional, parent)
TYPES: dict[str, tuple[bool, str | None]] = {
    "family": (False, None),
    "parent-of": (True, "family"),
    "partner-of": (False, "family"),
    "knows": (True, None),
}
EDGES = (
    ("gran", "mum", "parent-of"),
    ("mum", "kid", "parent-of"),
    ("mum", "dad", "partner-of"),
    ("kid", "friend", "knows"),
)


def _query(**condition: Any) -> dict[str, Any]:  # noqa: ANN401
    child = {"kind": "connection", "mode": "exists", **condition}
    if "item" in condition:
        child |= {"mode": "to", "item": str(IDS[condition["item"]])}
    return {"v": 1, "where": {"op": "and", "children": [child]}}


CASES: list[tuple[str, dict[str, Any], set[str]]] = [
    (
        "the family covers every subtype",
        _query(relationship="family"),
        {"gran", "mum", "kid", "dad"},
    ),
    (
        "lacking the family",
        _query(relationship="family", mode="none"),
        {"friend", "alone"},
    ),
    (
        "a subtype covers only itself",
        _query(relationship="partner-of"),
        {"mum", "dad"},
    ),
    (
        "each subtype keeps its direction going out",
        _query(relationship="family", direction="out"),
        {"gran", "mum", "dad"},
    ),
    (
        "and coming in",
        _query(relationship="family", direction="in"),
        {"mum", "kid", "dad"},
    ),
    (
        "to an item through any of them",
        _query(relationship="family", item="mum"),
        {"gran", "kid", "dad"},
    ),
    (
        "several hops follow the directed ones",
        _query(relationship="family", direction="in", depth=3, item="gran"),
        {"mum", "kid"},
    ),
    (
        "several hops with a far filter",
        _query(
            relationship="family",
            direction="out",
            depth=3,
            where={
                "op": "and",
                "children": [{"kind": "name", "op": "=", "value": "kid"}],
            },
        ),
        {"gran", "mum"},
    ),
]


async def _seed(repos: GraphRepos) -> None:
    for slug, (directional, parent) in TYPES.items():
        await repos.edge_types.add(
            EdgeType.create(
                owner_id=ALICE,
                slug=slug,
                label=slug.title(),
                directional=directional,
                parent=parent,
            )
        )
    for name in NAMES:
        node = Node.create(owner_id=ALICE, name=name, type="person")
        node.id = IDS[name]
        await repos.nodes.add(node)
    for source, target, slug in EDGES:
        await repos.edges.add(
            Edge.create(
                owner_id=ALICE, source_id=IDS[source], target_id=IDS[target], type=slug
            )
        )


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def seed(request: pytest.FixtureRequest) -> Callable[[], Awaitable[GraphRepos]]:
    """The same family on either adapter."""
    session = (
        None if request.param == "in_memory" else request.getfixturevalue("db_session")
    )

    async def build() -> GraphRepos:
        if session is None:
            provider = InMemoryExternalConditions()
            repos = build_in_memory_graph_repos(external=provider, definitions=provider)
        else:
            repos = build_search_graph_repos(session)
        await _seed(repos)
        return repos

    return build


@pytest.mark.parametrize(
    ("label", "raw", "expected"), CASES, ids=[case[0] for case in CASES]
)
async def test_a_family_in_a_connection_condition(
    seed: Callable[[], Awaitable[GraphRepos]],
    label: str,
    raw: dict[str, Any],
    expected: set[str],
) -> None:
    """Matching a parent matches its subtypes."""
    repos = await seed()
    scope = ContentFilter.of(ALICE)
    resolved, warnings = await prepare_query(repos, raw, TODAY, scope=scope)

    hits = await repos.nodes.search(
        scope=scope, resolved=resolved, after=None, limit=50
    )

    assert warnings == [], label
    assert {hit.node.name for hit in hits} == expected, label


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        ("any", {"gran": 1, "mum": 3, "kid": 1, "dad": 1, None: 2}),
        ("out", {"mum": 2, "kid": 1, "dad": 1, None: 3}),
    ],
)
async def test_grouping_by_a_family(
    seed: Callable[[], Awaitable[GraphRepos]],
    direction: str,
    expected: dict[str | None, int],
) -> None:
    """Each far item is a group, whichever subtype leads to it."""
    repos = await seed()

    result = await AggregateNodes(repos, InMemoryAccessGuard()).handle(
        AggregateNodesQuery(
            measures=[{"fn": "count"}],
            group_by={
                "by": "related",
                "relationship": "family",
                "direction": direction,
            },
        ),
        Actor(id=ALICE, roles=frozenset({"admin"})),
    )

    assert result.groups is not None
    sizes = {
        None if group.key is None else group.label: group.count
        for group in result.groups
    }
    assert sizes == expected
