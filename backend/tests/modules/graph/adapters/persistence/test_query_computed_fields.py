"""Filtering, sorting and totalling a computed field, on both adapters (#132).

The in-memory adapter works a value out with the Python evaluator and the Postgres one
with compiled SQL; every case runs on both, so they cannot drift apart.
"""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.domain.collection import Collection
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
from app.modules.graph.domain.aggregate import CurrencyValue, MeasureValue
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import InvalidQueryError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=132)
TODAY = date(2026, 11, 25)
SCOPE = ContentFilter.of(OWNER)
SMART_ID = uuid.UUID(int=1320)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))


def _field(kind: str, title: str) -> dict[str, Any]:
    return {"title": title, "x-menagerist": {"kind": kind}}


def _field_ref(key: str) -> dict[str, Any]:
    return {"op": "field", "key": key}


def _number(value: float) -> dict[str, Any]:
    return {"op": "literal", "type": "number", "value": value}


def _call(name: str, *args: dict[str, Any]) -> dict[str, Any]:
    return {"op": "call", "fn": name, "args": list(args)}


def _computed(title: str, result: str, expression: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": title,
        "x-menagerist": {
            "kind": "computed",
            "result": result,
            "expression": {"v": 1, "expr": expression},
        },
    }


_PERSON = {
    "type": "object",
    "properties": {
        "born": _field("partialdate", "Born"),
        "size": _field("number", "Size"),
        "nick": _field("text", "Nick"),
        "price": _field("money", "Price"),
        "age": _computed("Age", "number", _call("age", _field_ref("born"))),
        "double": _computed(
            "Double", "number", _call("multiply", _field_ref("size"), _number(2))
        ),
        "quad": _computed(
            "Quad", "number", _call("multiply", _field_ref("double"), _number(2))
        ),
        "birthday": _computed(
            "Birthday", "boolean", _call("is_anniversary_today", _field_ref("born"))
        ),
        "label": _computed(
            "Label",
            "text",
            _call(
                "concat",
                _field_ref("nick"),
                {"op": "literal", "type": "text", "value": "!"},
            ),
        ),
        "twice": _computed(
            "Twice",
            "money",
            _call("add_money", _field_ref("price"), _field_ref("price")),
        ),
    },
}
_KID = {
    "type": "object",
    "properties": {"school": _field("text", "School")},
}


def _gbp(value: float) -> dict[str, Any]:
    return {"value": value, "currency": "GBP"}


# name, type, attributes
ITEMS: list[tuple[str, str, dict[str, Any]]] = [
    (
        "Ada",
        "person",
        {"born": "1986-11-25", "size": 4, "nick": "ada", "price": _gbp(5)},
    ),
    ("Bob", "person", {"born": "1990-12-01", "size": 10, "price": _gbp(20)}),
    ("Cy", "person", {"born": "1990", "size": 1.5}),
    ("Dee", "person", {"nick": "dee"}),
    ("Eve", "person", {"born": "2000-01-01", "size": 7}),
    ("Fay", "kid", {"born": "2015-03-02", "size": 3}),
]


async def _seed(repos: GraphRepos) -> None:
    for slug, parent, schema in (
        ("person", None, _PERSON),
        ("kid", "person", _KID),
    ):
        await repos.node_types.add(
            NodeType.create(
                owner_id=OWNER,
                slug=slug,
                label=slug.title(),
                attributes_schema=schema,
                parent=parent,
            )
        )
    for name, node_type, attributes in ITEMS:
        await repos.nodes.add(
            Node.create(
                owner_id=OWNER, name=name, type=node_type, attributes=attributes
            )
        )


_AT_LEAST_FORTY: dict[str, Any] = {
    "v": 1,
    "where": {
        "op": "and",
        "children": [
            {"kind": "field", "type": "person", "key": "age", "op": ">=", "value": 40}
        ],
    },
}


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def seed(request: pytest.FixtureRequest) -> Callable[[], Awaitable[GraphRepos]]:
    """Seeds the same world on either adapter."""
    session = (
        None if request.param == "in_memory" else request.getfixturevalue("db_session")
    )

    async def build() -> GraphRepos:
        if session is None:
            provider = InMemoryExternalConditions()
            provider.add_collection(
                SMART_ID, owner_id=OWNER, definition=_AT_LEAST_FORTY
            )
            repos = build_in_memory_graph_repos(external=provider, definitions=provider)
        else:
            repos = build_search_graph_repos(session)
            collection = Collection.create(
                name="Forty and over",
                slug=Slug("forty"),
                owner_id=OWNER,
                definition=_AT_LEAST_FORTY,
            )
            collection.id = SMART_ID
            await SqlAlchemyCollectionRepository(session).add(collection)
        await _seed(repos)
        return repos

    return build


def _where(
    key: str,
    op: str,
    value: Any = None,  # noqa: ANN401
    type_slug: str = "person",
) -> dict[str, Any]:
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
    ("key", "op", "value", "expected"),
    [
        ("age", ">=", 36, ["Ada", "Cy"]),
        ("age", "<", 30, ["Eve", "Fay"]),
        ("age", "=", 35, ["Bob"]),
        ("age", "between", [30, 38], ["Bob", "Cy"]),
        ("age", "empty", None, ["Dee"]),
        ("age", "not_empty", None, ["Ada", "Bob", "Cy", "Eve", "Fay"]),
        # A complement matches an item with no value, as for a stored field.
        ("age", "!=", 40, ["Bob", "Cy", "Dee", "Eve", "Fay"]),
        ("double", ">", 10, ["Bob", "Eve"]),
        # A computed field that reads another computed field.
        ("quad", "=", 16, ["Ada"]),
        ("birthday", "=", True, ["Ada"]),
        ("birthday", "!=", True, ["Bob", "Cy", "Dee", "Eve", "Fay"]),
        ("label", "=", "ada!", ["Ada"]),
        ("label", "~", "e", ["Dee"]),
        ("twice", ">", {"value": 15, "currency": "GBP"}, ["Bob"]),
        ("twice", "<=", {"value": 10, "currency": "GBP"}, ["Ada"]),
        ("twice", "empty", None, ["Cy", "Dee", "Eve", "Fay"]),
    ],
)
async def test_a_computed_field_is_filtered_as_the_kind_it_gives(
    seed: Callable[[], Awaitable[GraphRepos]],
    key: str,
    op: str,
    value: Any,  # noqa: ANN401
    expected: list[str],
) -> None:
    """The same operators and rules as a stored field of that kind, on both adapters."""
    repos = await seed()

    assert await _names(repos, _where(key, op, value)) == expected


async def test_a_subtype_is_found_by_its_parents_computed_field(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Fay is a kid, and a kid has its parent's fields, computed ones included."""
    repos = await seed()

    assert await _names(repos, _where("age", "<", 18, type_slug="kid")) == ["Fay"]
    assert await _names(repos, _where("age", "<", 18)) == ["Fay"]


async def test_a_computed_field_orders_the_results(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Highest first, and items with no value last."""
    repos = await seed()
    ages = {
        "v": 1,
        "where": None,
        "sort": [{"by": "field", "type": "person", "key": "age", "dir": "desc"}],
    }
    doubles = {
        "v": 1,
        "where": None,
        "sort": [{"by": "field", "type": "person", "key": "double", "dir": "asc"}],
    }

    assert await _names(repos, ages, ordered=True) == [
        "Ada",
        "Cy",
        "Bob",
        "Eve",
        "Fay",
        "Dee",
    ]
    assert await _names(repos, doubles, ordered=True) == [
        "Cy",
        "Fay",
        "Ada",
        "Eve",
        "Bob",
        "Dee",
    ]


async def test_a_computed_field_can_be_filtered_and_sorted_together(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The condition and the ordering each work the value out."""
    repos = await seed()
    raw = {
        **_where("age", ">=", 30),
        "sort": [{"by": "field", "type": "person", "key": "double", "dir": "desc"}],
    }

    assert await _names(repos, raw, ordered=True) == ["Bob", "Ada", "Cy"]


async def test_a_computed_field_that_no_longer_checks_matches_nothing(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """A field it read has gone, so its value is missing and the search still runs."""
    repos = await seed()
    await repos.node_types.add(
        NodeType.create(
            owner_id=OWNER,
            slug="ghost",
            label="Ghost",
            attributes_schema={
                "type": "object",
                "properties": {
                    "age": _computed("Age", "number", _call("age", _field_ref("born")))
                },
            },
        )
    )
    await repos.nodes.add(
        Node.create(owner_id=OWNER, name="Casper", type="ghost", attributes={})
    )

    assert await _names(repos, _where("age", "empty", type_slug="ghost")) == ["Casper"]
    assert await _names(repos, _where("age", ">", 0, type_slug="ghost")) == []


async def test_a_computed_field_cannot_be_compared_with_another_field(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """A computed field is not a stored one, so it is no target for a reference."""
    repos = await seed()

    with pytest.raises(InvalidQueryError):
        await prepare_query(
            repos,
            _where("size", ">", {"ref": "age"}),
            TODAY,
            scope=SCOPE,
        )


def _measure(fn: str, key: str) -> dict[str, Any]:
    return {"fn": fn, "type": "person", "key": key}


@pytest.mark.parametrize(
    ("measure", "expected"),
    [
        (_measure("avg", "age"), MeasureValue(value=29.6)),
        (_measure("sum", "age"), MeasureValue(value=148)),
        (_measure("max", "age"), MeasureValue(value=40)),
        (_measure("min", "age"), MeasureValue(value=11)),
        (_measure("count", "age"), MeasureValue(value=5)),
        # A computed field that reads another computed field.
        (_measure("sum", "quad"), MeasureValue(value=102)),
        (_measure("distinct", "label"), MeasureValue(value=2)),
        (
            _measure("sum", "twice"),
            MeasureValue(currencies=(CurrencyValue(currency="GBP", value=50),)),
        ),
    ],
    ids=lambda case: f"{case}"[:40],
)
async def test_a_computed_field_is_totalled_as_the_kind_it_gives(
    seed: Callable[[], Awaitable[GraphRepos]],
    measure: dict[str, Any],
    expected: MeasureValue,
) -> None:
    """A total reads the worked-out value as it reads a stored one, on both adapters."""
    repos = await seed()
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    result = await use_case.handle(AggregateNodesQuery(measures=[measure]), ACTOR)

    assert result.warnings == []
    assert result.values == [expected]


async def test_a_total_covers_only_the_items_a_search_matches(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The query filters on one computed field while another is averaged."""
    repos = await seed()
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    result = await use_case.handle(
        AggregateNodesQuery(
            query=_where("age", ">=", 36), measures=[_measure("avg", "double")]
        ),
        ACTOR,
    )

    # Ada (8) and Cy (3).
    assert result.values == [MeasureValue(value=5.5)]


async def test_items_cannot_be_grouped_by_a_computed_field(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Groups are named by stored values, so the refusal is plain."""
    repos = await seed()
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    with pytest.raises(InvalidQueryError, match="worked-out"):
        await use_case.handle(
            AggregateNodesQuery(
                measures=[{"fn": "count"}],
                group_by={"by": "field", "type": "person", "key": "label"},
            ),
            ACTOR,
        )


async def test_a_smart_collection_on_a_computed_field_works_inside_a_search(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """A collection's own search is inlined, so what it works out must come too."""
    repos = await seed()
    in_it = {
        "v": 1,
        "where": {
            "op": "and",
            "children": [{"kind": "collection", "mode": "any", "in": [str(SMART_ID)]}],
        },
    }
    use_case = AggregateNodes(repos, InMemoryAccessGuard(), today=lambda: TODAY)

    assert await _names(repos, in_it) == ["Ada"]
    result = await use_case.handle(
        AggregateNodesQuery(query=in_it, measures=[_measure("avg", "age")]), ACTOR
    )
    assert result.values == [MeasureValue(value=40)]
