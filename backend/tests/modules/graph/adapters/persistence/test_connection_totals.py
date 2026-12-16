"""Totals over connections: scenarios on both adapters, through the use case."""

import uuid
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
from app.modules.graph.domain.aggregate import CurrencyValue, MeasureValue
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import InvalidQueryError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=501)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))

_SCHEMA = {
    "type": "object",
    "properties": {
        "paid": {"type": "number"},
        "cost": {"type": "object", "x-menagerist": {"kind": "money"}},
        "where": {"type": "object", "x-menagerist": {"kind": "location"}},
    },
}


def _gbp(value: float) -> dict[str, Any]:
    return {"value": value, "currency": "GBP"}


# seller, buyer, relationship, details
EDGES: list[tuple[str, str, str, dict[str, Any]]] = [
    ("poster", "shop", "bought-from", {"paid": 40, "cost": _gbp(40)}),
    ("poster", "shop", "bought-from", {"paid": 10, "cost": _gbp(5)}),
    (
        "lamp",
        "shop",
        "bought-from",
        {"paid": 25, "cost": {"value": 7, "currency": "USD"}},
    ),
    ("radio", "shop", "bought-from", {}),
    # A subtype: read with the parent's fields.
    ("vase", "shop", "won-from", {"paid": 100, "where": {"lat": 51.5, "lon": -0.1}}),
]
NAMES = ("poster", "lamp", "radio", "vase", "stray", "shop")
# Everything else is a "thing".
TYPES = {"lamp": "other", "vase": "other", "shop": "shop"}


def _measure(fn: str, key: str | None = None, **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    measure: dict[str, Any] = {"fn": fn, "on": "connections", **extra}
    if key is not None:
        measure.update(type="bought-from", key=key)
    return measure


def _named(*names: str) -> dict[str, Any]:
    """A query matching the items with one of these names."""
    leaves = [{"kind": "name", "op": "=", "value": name} for name in names]
    return {"v": 1, "where": {"op": "or", "children": leaves}}


EVERYTHING: dict[str, Any] = {"v": 1}
CASES: list[tuple[str, dict[str, Any], dict[str, Any], MeasureValue]] = [
    ("count the connections", EVERYTHING, _measure("count"), MeasureValue(value=5)),
    ("add up a number", EVERYTHING, _measure("sum", "paid"), MeasureValue(value=175)),
    (
        "average a number",
        EVERYTHING,
        _measure("avg", "paid"),
        MeasureValue(value=43.75),
    ),
    ("largest", EVERYTHING, _measure("max", "paid"), MeasureValue(value=100)),
    (
        "money is added per currency",
        EVERYTHING,
        _measure("sum", "cost"),
        MeasureValue(
            currencies=(
                CurrencyValue(currency="GBP", value=45),
                CurrencyValue(currency="USD", value=7),
            )
        ),
    ),
    (
        "those with a place",
        EVERYTHING,
        _measure("count", "where"),
        MeasureValue(value=1),
    ),
    (
        "connections of one item",
        _named("poster"),
        _measure("sum", "paid"),
        MeasureValue(value=50),
    ),
    (
        "a connection counts once when both ends match",
        _named("poster", "shop"),
        _measure("count"),
        MeasureValue(value=5),
    ),
    (
        "one end is enough",
        _named("lamp"),
        _measure("count"),
        MeasureValue(value=1),
    ),
    ("an item with none", _named("stray"), _measure("count"), MeasureValue(value=0)),
    (
        "a connection type that is gone has no value",
        EVERYTHING,
        {**_measure("sum", "paid"), "type": "sold-to"},
        MeasureValue(),
    ),
]


async def _seed(repos: GraphRepos) -> None:
    for slug in ("thing", "other", "shop"):
        await repos.node_types.add(
            NodeType.create(owner_id=OWNER, slug=slug, label=slug.title())
        )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER,
            slug="bought-from",
            label="Bought from",
            attributes_schema=_SCHEMA,
        )
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER, slug="won-from", label="Won from", parent="bought-from"
        )
    )
    ids: dict[str, uuid.UUID] = {}
    for name in NAMES:
        node = Node.create(owner_id=OWNER, name=name, type=TYPES.get(name, "thing"))
        await repos.nodes.add(node)
        ids[name] = node.id
    for source, target, relationship, attributes in EDGES:
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=ids[source],
                target_id=ids[target],
                type=relationship,
                attributes=attributes,
            )
        )


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def world(request: pytest.FixtureRequest) -> Callable[[], Awaitable[AggregateNodes]]:
    """Seeds the same world on either adapter; awaiting it gives the use case."""
    session = (
        None if request.param == "in_memory" else request.getfixturevalue("db_session")
    )

    async def build() -> AggregateNodes:
        if session is None:
            provider = InMemoryExternalConditions()
            repos = build_in_memory_graph_repos(external=provider, definitions=provider)
        else:
            repos = build_search_graph_repos(session)
        await _seed(repos)
        return AggregateNodes(repos, InMemoryAccessGuard())

    return build


@pytest.mark.parametrize(
    ("label", "query", "measure", "expected"), CASES, ids=[c[0] for c in CASES]
)
async def test_scenario(
    world: Callable[[], Awaitable[AggregateNodes]],
    label: str,
    query: dict[str, Any],
    measure: dict[str, Any],
    expected: MeasureValue,
) -> None:
    """Each scenario gives the same answer on both adapters."""
    result = await (await world()).handle(
        AggregateNodesQuery(query=query, measures=[measure]), ACTOR
    )

    assert result.values == [expected]


async def test_items_and_connections_answer_in_order(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """A request can mix measures over items and over connections."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            measures=[{"fn": "count"}, _measure("count"), {"fn": "count"}]
        ),
        ACTOR,
    )

    assert [v.value for v in result.values] == [6, 5, 6]


async def test_a_gone_connection_field_is_warned_about(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """The warning points at the measure, as for an item field."""
    result = await (await world()).handle(
        AggregateNodesQuery(measures=[_measure("sum", "gone")]), ACTOR
    )

    assert [w.path for w in result.warnings] == ["measures[0]"]


async def test_connections_are_totalled_in_each_group_they_touch(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """A group holds the connections at either end of its items, each once."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            measures=[
                _measure("count"),
                _measure("sum", "paid"),
                _measure("sum", "cost"),
            ],
            group_by={"by": "type", "order": "key"},
        ),
        ACTOR,
    )

    found = {g.key: g.values for g in result.groups or []}
    assert found["thing"][:2] == [MeasureValue(value=3), MeasureValue(value=50)]
    assert found["other"][:2] == [MeasureValue(value=2), MeasureValue(value=125)]
    assert found["shop"][:2] == [MeasureValue(value=5), MeasureValue(value=175)]
    assert found["thing"][2] == MeasureValue(
        currencies=(CurrencyValue(currency="GBP", value=45),)
    )
    assert found["other"][2] == MeasureValue(
        currencies=(CurrencyValue(currency="USD", value=7),)
    )


async def test_a_group_total_of_connections_follows_the_filter(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """Only the matching items bring their connections into a group."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            query=_named("poster", "lamp"),
            measures=[_measure("count")],
            group_by={"by": "type", "order": "key"},
        ),
        ACTOR,
    )

    assert {g.key: g.values[0].value for g in result.groups or []} == {
        "thing": 2,
        "other": 1,
    }


async def test_the_groups_left_out_total_their_connections_as_other(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """Groups past the limit are gathered, with the connections touching their items."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            measures=[_measure("count")],
            group_by={"by": "type", "order": "key", "limit": 1},
        ),
        ACTOR,
    )

    assert [g.key for g in result.groups or []] == ["other"]
    assert result.other is not None
    assert result.other.groups == 2
    assert result.other.values[0].value == 5


async def test_connections_are_totalled_by_their_own_type(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """Each connection is in the one group of its type, named by the type's label."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            measures=[_measure("count"), _measure("sum", "paid")],
            group_by={"by": "connection", "order": "key"},
        ),
        ACTOR,
    )

    found = {g.key: g for g in result.groups or []}
    assert {k: g.label for k, g in found.items()} == {
        "bought-from": "Bought from",
        "won-from": "Won from",
    }
    assert {k: g.count for k, g in found.items()} == {"bought-from": 4, "won-from": 1}
    assert found["bought-from"].values == [
        MeasureValue(value=4),
        MeasureValue(value=75),
    ]
    assert found["won-from"].values == [MeasureValue(value=1), MeasureValue(value=100)]


async def test_the_connection_types_follow_the_filter(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """Only connections touching a matching item are in any group."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            query=_named("lamp"),
            measures=[_measure("count")],
            group_by={"by": "connection", "order": "key"},
        ),
        ACTOR,
    )

    assert {g.key: g.values[0].value for g in result.groups or []} == {"bought-from": 1}


async def test_the_connection_types_left_out_are_totalled_as_other(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """Types past the limit are gathered, with their connections."""
    result = await (await world()).handle(
        AggregateNodesQuery(
            measures=[_measure("count"), _measure("sum", "paid")],
            group_by={"by": "connection", "order": "key", "limit": 1},
        ),
        ACTOR,
    )

    assert [g.key for g in result.groups or []] == ["bought-from"]
    assert result.other is not None
    assert result.other.groups == 1
    assert result.other.count == 1
    assert result.other.values == [MeasureValue(value=1), MeasureValue(value=100)]


async def test_items_cannot_be_split_by_connection_type(
    world: Callable[[], Awaitable[AggregateNodes]],
) -> None:
    """A connection type says nothing of an item."""
    with pytest.raises(InvalidQueryError):
        await (await world()).handle(
            AggregateNodesQuery(
                measures=[{"fn": "count"}], group_by={"by": "connection"}
            ),
            ACTOR,
        )
