"""A computed field that counts or reads connected items, on both adapters (#130, #131).

Searching, sorting, totalling and the item page's own values all read one value, so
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
    computed_for_cards,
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


def _reads(
    function: str, key: str, result: str = "number", on: str = "item"
) -> dict[str, Any]:
    return {
        "op": "related",
        "fn": function,
        "relationship": "signed",
        "direction": "in",
        "on": on,
        "key": key,
        "result": result,
    }


_KEEN = {
    "op": "and",
    "children": [
        {
            "kind": "field",
            "field_kind": "number",
            "key": "rating",
            "op": ">=",
            "value": 3,
        }
    ],
}


_KEEN_TYPED = {
    "op": "and",
    "children": [
        {"kind": "field", "type": "person", "key": "rating", "op": ">=", "value": 3}
    ],
}


def _filtered(function: str, where: dict[str, Any], **extra: str) -> dict[str, Any]:
    step = (
        _reads(function, "rating") if function != "count" else _related("signed", "in")
    )
    return {**step, **extra, "where": where}


def _computed(
    title: str, expression: dict[str, Any], result: str = "number"
) -> dict[str, Any]:
    return {
        "title": title,
        "x-menagerist": {
            "kind": "computed",
            "result": result,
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
        # Only the signers rated 3 or more.
        "keen": _computed("Keen", _filtered("count", _KEEN)),
        "keen_total": _computed("Keen total", _filtered("sum", _KEEN)),
        # The same filter, naming the item type the field belongs to.
        "keen_typed": _computed("Keen typed", _filtered("count", _KEEN_TYPED)),
        # A field that is not there matches nothing; a filter that does not parse
        # leaves its step missing.
        "nobody": _computed(
            "Nobody",
            _filtered(
                "count",
                {
                    "op": "and",
                    "children": [
                        {
                            "kind": "field",
                            "type": "person",
                            "key": "no",
                            "op": "=",
                            "value": 1,
                        }
                    ],
                },
            ),
        ),
        "broken": _computed(
            "Broken",
            _filtered("count", {"op": "and", "children": [{"kind": "nonsense"}]}),
        ),
        "rated": _computed("Rated", _reads("sum", "rating")),
        "mean": _computed("Mean", _reads("avg", "rating")),
        "best": _computed("Best", _reads("max", "rating")),
        "first": _computed(
            "First", _reads("min", "when", "date", "connection"), "date"
        ),
        "last": _computed("Last", _reads("max", "when", "date", "connection"), "date"),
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
    "properties": {
        "rating": {"title": "Rating", "type": "number"},
        "signed": _computed("Signed", _related("signed", "out")),
    },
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
        ("Ann", "person", OWNER, {"rating": 5}),
        ("Bob", "person", OWNER, {"rating": 2.5}),
        ("Cy", "person", OWNER, {"rating": 100}),
        # Text is not a number, so it is left out.
        ("Dee", "person", OWNER, {"rating": "high"}),
        ("Eve", "person", OTHER, {"rating": 1000}),
    ):
        node = Node.create(
            owner_id=owner, name=name, type=type_slug, attributes=attributes
        )
        await repos.nodes.add(node)
        nodes[name] = node
    # Cy is deleted and Eve is someone else's: neither counts for the viewer.
    nodes["Cy"].soft_delete()
    await repos.nodes.save(nodes["Cy"])
    for source, target, relationship, attributes in (
        ("Ann", "A", "signed", {"when": "2020-05-01"}),
        ("Bob", "A", "signed", {"when": "2019-01-31"}),
        ("Cy", "A", "signed", {}),
        ("Dee", "A", "countersigned", {}),
        ("Eve", "A", "signed", {}),
        ("Ann", "B", "signed", {"when": "2018-01-01"}),
        ("A", "B", "neighbour", {}),
        ("C", "A", "neighbour", {}),
    ):
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=nodes[source].id,
                target_id=nodes[target].id,
                type=relationship,
                attributes=attributes,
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
        # Ann only: Bob is under 3, Dee's text is not a number, Cy is deleted and Eve
        # is someone else's. The same filter totals only what it lets through.
        ("poster", "keen", "=", 1, ["A", "B"]),
        ("poster", "keen", "=", 0, ["C"]),
        ("poster", "keen_typed", "=", 1, ["A", "B"]),
        ("poster", "keen_total", "=", 5, ["A", "B"]),
        ("poster", "keen_total", "empty", None, ["C"]),
        ("poster", "nobody", "=", 0, ["A", "B", "C"]),
        ("poster", "broken", "empty", None, ["A", "B", "C"]),
        # Out, from the signer's end.
        ("person", "signed", ">=", 2, ["Ann"]),
        # Ann's 5 and Bob's 2.5; Dee's text and the deleted and unseen are left out.
        ("poster", "rated", ">", 7, ["A"]),
        ("poster", "rated", ">=", 5, ["A", "B"]),
        ("poster", "rated", "empty", None, ["C"]),
        ("poster", "mean", "=", 3.75, ["A"]),
        ("poster", "best", "=", 5, ["A", "B"]),
        # A date on the connection itself.
        ("poster", "first", "<", "2019-06-01", ["A", "B"]),
        ("poster", "last", ">", "2020-01-01", ["A"]),
        # A formula that adds a count to a stored number.
        ("poster", "plus", "=", 5, ["A"]),
    ],
)
async def test_a_count_of_connected_items_is_searched_as_a_number(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
    type_slug: str,
    key: str,
    op: str,
    value: float | str | None,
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


async def test_a_filtered_count_is_totalled(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
) -> None:
    """A total reads the filtered count a search does: one each for A and B."""
    repos, _ = await world()
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    result = await use_case.handle(
        AggregateNodesQuery(measures=[{"fn": "sum", "type": "poster", "key": "keen"}]),
        ACTOR,
    )

    assert result.values == [MeasureValue(value=2)]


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
        "keen": Decimal(1),
        "keen_total": Decimal(5),
        "keen_typed": Decimal(1),
        "nobody": Decimal(0),
        "broken": None,
        "rated": Decimal("7.5"),
        "mean": Decimal("3.75"),
        "best": Decimal(5),
        "first": date(2019, 1, 31),
        "last": date(2020, 5, 1),
        "plus": Decimal(5),
    }


def _shelf(**highlights: str) -> dict[str, Any]:
    """A type with a worked-out count, a stored number and a bar over the two."""
    keys = list(highlights.values())
    return {
        "type": "object",
        "properties": {
            "weight": {"title": "Weight", "type": "number"},
            "signatures": _computed("Signatures", _related("signed", "in")),
            "have": {
                "title": "Have",
                "type": "null",
                "x-menagerist": {"kind": "progress", "done": "weight", "total": "x"},
            },
        },
        "x-menagerist": {
            "version": 1,
            "highlights": {"card": [{"key": key} for key in keys]},
        },
    }


async def test_a_page_of_cards_gets_its_worked_out_values_together(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
) -> None:
    """Only a type whose card shows a worked-out value is worked out, in one go."""
    repos, nodes = await world()
    shown = _shelf(count="signatures")
    plain = _shelf()
    bar = _shelf(bar="have")
    bar["properties"]["have"]["x-menagerist"]["total"] = "signatures"
    stored = _shelf(bar="have")
    stored["properties"]["have"]["x-menagerist"].update(total="weight")
    for slug, schema in (
        ("shelf", shown),
        ("rack", plain),
        ("tray", bar),
        ("crate", stored),
    ):
        await repos.node_types.add(
            NodeType.create(
                owner_id=OWNER, slug=slug, label=slug.title(), attributes_schema=schema
            )
        )
    made: dict[str, Node] = {}
    for name, slug in (("S1", "shelf"), ("S2", "shelf"), ("R", "rack"), ("T", "tray")):
        node = Node.create(owner_id=OWNER, name=name, type=slug, attributes={})
        await repos.nodes.add(node)
        made[name] = node
    stray = Node.create(owner_id=OWNER, name="Stray", type="crate", attributes={})
    untyped = Node.create(owner_id=OWNER, name="Untyped", type=None, attributes={})
    for extra in (stray, untyped):
        await repos.nodes.add(extra)
    for signer, target in (("Ann", "S1"), ("Ann", "S2"), ("Bob", "S2"), ("Ann", "T")):
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=nodes[signer].id,
                target_id=made[target].id,
                type="signed",
                attributes={},
            )
        )

    found = await computed_for_cards(
        repos,
        [
            *made.values(),
            stray,
            untyped,
            Node.create(owner_id=OWNER, name="Gone", type="gone"),
        ],
        scope=SCOPE,
        today=TODAY,
    )

    # The rack shows nothing worked out, a crate's bar reads stored numbers, an untyped
    # item or one of a type that has gone has no fields.
    assert set(found) == {made["S1"].id, made["S2"].id, made["T"].id}
    counts = {
        name: {v.key: v.value for v in found[made[name].id]}["signatures"]
        for name in ("S1", "S2", "T")
    }
    assert counts == {"S1": Decimal(1), "S2": Decimal(2), "T": Decimal(1)}
    # The same as the item page gives for one item.
    item = GetComputedValues(repos, InMemoryAccessGuard(), today=lambda: TODAY)
    alone = await item.handle(GetComputedValuesQuery(node_id=made["S2"].id), ACTOR)
    assert found[made["S2"].id] == alone


async def test_no_cards_means_nothing_to_work_out(
    world: Callable[[], Awaitable[tuple[GraphRepos, dict[str, Node]]]],
) -> None:
    """An empty page is not worked out."""
    repos, _ = await world()

    assert await computed_for_cards(repos, [], scope=SCOPE, today=TODAY) == {}
