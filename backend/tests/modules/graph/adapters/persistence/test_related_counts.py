"""A computed field that counts connected items, on both adapters (#130).

Searching, sorting, totalling and the item page's own values all read one number, so
every case runs on the in-memory adapter and on Postgres.
"""

import uuid
from datetime import date
from decimal import Decimal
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
from app.modules.graph.application.get_computed_values import (
    GetComputedValues,
    GetComputedValuesQuery,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.aggregate import MeasureValue
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=130)
OTHER = uuid.UUID(int=131)
TODAY = date(2026, 12, 1)
SCOPE = ContentFilter.of(OWNER)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))


def _related(relationship: str, direction: str) -> dict[str, Any]:
    return {
        "op": "related",
        "fn": "count",
        "relationship": relationship,
        "direction": direction,
    }


def _computed(title: str, expression: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": title,
        "x-menagerist": {
            "kind": "computed",
            "result": "number",
            "expression": {"v": 1, "expr": expression},
        },
    }


_POSTER = {
    "type": "object",
    "properties": {
        "weight": {"title": "Weight", "type": "number"},
        "signatures": _computed("Signatures", _related("signed", "in")),
        "contacts": _computed("Contacts", _related("neighbour", "any")),
        "ghosts": _computed("Ghosts", _related("gone", "any")),
        "plus": _computed(
            "Plus",
            {
                "op": "call",
                "fn": "add",
                "args": [
                    {"op": "field", "key": "signatures"},
                    {"op": "field", "key": "weight"},
                ],
            },
        ),
    },
}
_PERSON = {
    "type": "object",
    "properties": {"signed": _computed("Signed", _related("signed", "out"))},
}


async def _seed(repos: GraphRepos) -> dict[str, Node]:
    for slug, schema in (("poster", _POSTER), ("person", _PERSON)):
        await repos.node_types.add(
            NodeType.create(
                owner_id=OWNER, slug=slug, label=slug.title(), attributes_schema=schema
            )
        )
    for slug, parent, directional in (
        ("signed", None, True),
        ("countersigned", "signed", True),
        ("neighbour", None, False),
    ):
        await repos.edge_types.add(
            EdgeType.create(
                owner_id=OWNER,
                slug=slug,
                label=slug.title(),
                parent=parent,
                directional=directional,
            )
        )
    nodes: dict[str, Node] = {}
    for name, type_slug, owner, attributes in (
        ("A", "poster", OWNER, {"weight": 2}),
        ("B", "poster", OWNER, {"weight": 1}),
        ("C", "poster", OWNER, {}),
        ("Ann", "person", OWNER, {}),
        ("Bob", "person", OWNER, {}),
        ("Cy", "person", OWNER, {}),
        ("Dee", "person", OWNER, {}),
        ("Eve", "person", OTHER, {}),
    ):
        node = Node.create(
            owner_id=owner, name=name, type=type_slug, attributes=attributes
        )
        await repos.nodes.add(node)
        nodes[name] = node
    # Cy is deleted and Eve is someone else's: neither counts for the viewer.
    nodes["Cy"].soft_delete()
    await repos.nodes.save(nodes["Cy"])
    for source, target, relationship in (
        ("Ann", "A", "signed"),
        ("Bob", "A", "signed"),
        ("Cy", "A", "signed"),
        ("Dee", "A", "countersigned"),
        ("Eve", "A", "signed"),
        ("Ann", "B", "signed"),
        ("A", "B", "neighbour"),
        ("C", "A", "neighbour"),
    ):
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=nodes[source].id,
                target_id=nodes[target].id,
                type=relationship,
            )
        )
    return nodes


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def world(
    request: pytest.FixtureRequest,
) -> Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]]:
    """Seeds the same world on either adapter."""
    session = (
        None if request.param == "in_memory" else request.getfixturevalue("db_session")
    )

    async def build() -> tuple[GraphRepos, dict[str, Node]]:
        if session is None:
            provider = InMemoryExternalConditions()
            repos = build_in_memory_graph_repos(external=provider, definitions=provider)
        else:
            repos = build_search_graph_repos(session)
        return repos, await _seed(repos)

    return build


def _where(type_slug: str, key: str, op: str, value: Any = None) -> dict[str, Any]:  # noqa: ANN401
    leaf: dict[str, Any] = {"kind": "field", "type": type_slug, "key": key, "op": op}
    if value is not None:
        leaf["value"] = value
    return {"v": 1, "where": {"op": "and", "children": [leaf]}}


async def _names(
    repos: GraphRepos, raw: dict[str, Any], *, ordered: bool = False
) -> list[str]:
    resolved, warnings = await prepare_query(repos, raw, TODAY, scope=SCOPE)
    assert warnings == []
    hits = await repos.nodes.search(
        scope=SCOPE, resolved=resolved, after=None, limit=100
    )
    names = [hit.node.name for hit in hits]
    return names if ordered else sorted(names)


@pytest.mark.parametrize(
    ("type_slug", "key", "op", "value", "expected"),
    [
        # Ann and Bob, and Dee by a subtype of the relationship; Cy is deleted and Eve
        # is not the viewer's.
        ("poster", "signatures", "=", 3, ["A"]),
        ("poster", "signatures", ">=", 1, ["A", "B"]),
        ("poster", "signatures", "=", 0, ["C"]),
        # Either end of a connection with no direction counts.
        ("poster", "contacts", "=", 2, ["A"]),
        ("poster", "contacts", "=", 1, ["B", "C"]),
        # A relationship that no longer exists counts none.
        ("poster", "ghosts", "=", 0, ["A", "B", "C"]),
        # Out, from the signer's end.
        ("person", "signed", ">=", 2, ["Ann"]),
        # A formula that adds a count to a stored number.
        ("poster", "plus", "=", 5, ["A"]),
    ],
)
async def test_a_count_of_connected_items_is_searched_as_a_number(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
    type_slug: str,
    key: str,
    op: str,
    value: int,
    expected: list[str],
) -> None:
    """The count follows direction, subtypes and what the viewer can see."""
    repos, _ = await world()

    assert await _names(repos, _where(type_slug, key, op, value)) == expected


async def test_a_count_orders_a_search(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
) -> None:
    """Most signed first, on both adapters."""
    repos, _ = await world()
    raw = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [{"kind": "type", "mode": "any", "in": ["poster"]}],
        },
        "sort": [{"by": "field", "type": "poster", "key": "signatures", "dir": "desc"}],
    }

    assert await _names(repos, raw, ordered=True) == ["A", "B", "C"]


@pytest.mark.parametrize(
    ("fn", "expected"),
    [("sum", 4), ("max", 3), ("min", 0), ("avg", 1.333333)],
)
async def test_a_count_is_totalled(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
    fn: str,
    expected: float,
) -> None:
    """A total of a count reads the same number a search does."""
    repos, _ = await world()
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    result = await use_case.handle(
        AggregateNodesQuery(
            measures=[{"fn": fn, "type": "poster", "key": "signatures"}]
        ),
        ACTOR,
    )

    assert result.values == [MeasureValue(value=expected)]


async def test_the_item_page_gives_the_same_counts(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
) -> None:
    """Read-time values come from the repository, not from a second set of rules."""
    repos, nodes = await world()
    use_case = GetComputedValues(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    values = await use_case.handle(GetComputedValuesQuery(node_id=nodes["A"].id), ACTOR)

    assert {v.key: v.value for v in values} == {
        "signatures": Decimal(3),
        "contacts": Decimal(2),
        "ghosts": Decimal(0),
        "plus": Decimal(5),
    }
