"""Conditions on a connection's own fields: one table of scenarios, both adapters."""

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
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import (
    InvalidQueryError,
    parse_query,
    rename_relationship,
)
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=401)
TODAY = date(2026, 12, 15)
SCOPE = ContentFilter.of(OWNER)

_PLACE_FIELD = {"type": "object", "x-menagerist": {"kind": "location"}}
_DATE_FIELD = {"type": "string", "format": "date", "x-menagerist": {"kind": "date"}}
_SCHEMA = {
    "type": "object",
    "properties": {
        "price": {"type": "number"},
        "note": {"type": "string"},
        "paid": {"type": "number"},
        "asked": {"type": "number"},
        "where": _PLACE_FIELD,
        "due": _DATE_FIELD,
        "back": _DATE_FIELD,
    },
}

# seller, buyer, relationship, details
EDGES: list[tuple[str, str, str, dict[str, Any]]] = [
    (
        "poster",
        "shop",
        "bought-from",
        {
            "price": 12,
            "note": "Signed copy",
            "where": {"lat": 50.26, "lon": -5.05},
            "due": "2026-12-01",
            "back": "2026-12-10",
        },
    ),
    (
        "poster",
        "shop",
        "bought-from",
        {"price": 40, "asked": 30, "paid": 40, "due": "2026-12-31"},
    ),
    (
        "lamp",
        "shop",
        "bought-from",
        {
            "price": 30,
            "asked": 30,
            "paid": 25,
            "where": {"lat": 51.5, "lon": -0.12},
            "due": "2026-12-01",
        },
    ),
    ("radio", "shop", "bought-from", {}),
    # A subtype of `bought-from`: its connections are read with the parent's fields.
    ("vase", "shop", "won-from", {"price": 50}),
]
NAMES = ("poster", "lamp", "radio", "vase", "stray", "shop")


def _field(op: str, value: Any = None, key: str = "price") -> dict[str, Any]:  # noqa: ANN401
    leaf = {"kind": "field", "type": "bought-from", "key": key, "op": op}
    return leaf if value is None else {**leaf, "value": value}


def _bought(
    *children: dict[str, Any],
    mode: str = "exists",
    op: str = "and",
    **extra: Any,  # noqa: ANN401
) -> dict[str, Any]:
    connection: dict[str, Any] = {
        "kind": "connection",
        "mode": mode,
        "relationship": "bought-from",
        "direction": "out",
        "details": {"op": op, "children": list(children)},
        **extra,
    }
    return {"v": 1, "where": {"op": "and", "children": [connection]}}


def _text(q: str, *, connections: bool | None = None) -> dict[str, Any]:
    leaf: dict[str, Any] = {"kind": "text", "q": q}
    if connections is not None:
        leaf["connections"] = connections
    return {"v": 1, "where": {"op": "and", "children": [leaf]}}


def _counted(
    count: int,
    *details: dict[str, Any],
    op: str = "gte",
    direction: str = "any",
    **extra: Any,  # noqa: ANN401
) -> dict[str, Any]:
    connection: dict[str, Any] = {
        "kind": "connection",
        "mode": "exists",
        "relationship": "bought-from",
        "direction": direction,
        "count": count,
        "count_op": op,
        **extra,
    }
    if details:
        connection["details"] = {"op": "and", "children": list(details)}
    return {"v": 1, "where": {"op": "and", "children": [connection]}}


CASES: list[tuple[str, dict[str, Any], set[str]]] = [
    # A date relative to today, with an empty field, on the same connection.
    (
        "not back and due before today",
        _bought(_field("empty", key="back"), _field("<", {"rel": "0d"}, key="due")),
        {"lamp"},
    ),
    (
        "not back and due today or later",
        _bought(_field("empty", key="back"), _field(">=", {"rel": "0d"}, key="due")),
        {"poster"},
    ),
    ("at least two connections", _counted(2), {"poster", "shop"}),
    ("exactly one connection", _counted(1, op="eq"), {"lamp", "radio", "vase"}),
    (
        "at most one connection includes none",
        _counted(1, op="lte"),
        {"lamp", "radio", "vase", "stray"},
    ),
    ("counted from one end", _counted(2, direction="out"), {"poster"}),
    ("counted among those with a detail", _counted(2, _field(">", 20)), {"shop"}),
    (
        "twice to the same item",
        _counted(2, same=True),
        {"poster", "shop"},
    ),
    ("three times to the same item", _counted(3, same=True), set()),
    (
        "once to the same item",
        _counted(1, op="eq", same=True),
        {"lamp", "radio", "vase", "shop"},
    ),
    ("over a price", _bought(_field(">", 20)), {"poster", "lamp", "vase"}),
    (
        "one connection has to meet every condition",
        _bought(_field("<", 20), _field("~", "signed", key="note")),
        {"poster"},
    ),
    (
        "conditions met only by different connections do not count",
        _bought(_field(">", 20), _field("~", "signed", key="note")),
        set(),
    ),
    (
        "either condition",
        _bought(_field("=", 30), _field("~", "signed", key="note"), op="or"),
        {"poster", "lamp"},
    ),
    (
        "compared with another field of the connection",
        _bought(_field(">", {"ref": "asked"}, key="paid")),
        {"poster"},
    ),
    ("an empty field", _bought(_field("empty")), {"radio"}),
    (
        "near a place",
        _bought(
            _field("near", {"lat": 50.26, "lon": -5.05, "radius_m": 5000}, "where")
        ),
        {"poster"},
    ),
    (
        "inside a box",
        _bought(
            _field("within", {"south": 51, "west": -1, "north": 52, "east": 1}, "where")
        ),
        {"lamp"},
    ),
    (
        "with a place",
        _bought(_field("not_empty", key="where")),
        {"poster", "lamp"},
    ),
    (
        "lacks a connection that matches",
        _bought(_field(">", 20), mode="none"),
        {"radio", "stray", "shop"},
    ),
    (
        "from either end",
        _bought(_field(">", 45), direction="any"),
        {"vase", "shop"},
    ),
    ("a field that is gone matches nothing", _bought(_field("=", 1, "gone")), set()),
    ("text on a connection is not found by default", _text("signed"), set()),
    (
        "text on a connection is found at both its ends",
        _text("SIGNED", connections=True),
        {"poster", "shop"},
    ),
    (
        "text on an item still matches with connections",
        _text("lamp", connections=True),
        {"lamp"},
    ),
]


async def _seed(repos: GraphRepos) -> dict[str, uuid.UUID]:
    await repos.node_types.add(
        NodeType.create(owner_id=OWNER, slug="thing", label="Thing")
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
        node = Node.create(owner_id=OWNER, name=name, type="thing")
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
    return ids


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def seed(request: pytest.FixtureRequest) -> Callable[[], Awaitable[GraphRepos]]:
    """Seeds the same world on either adapter; awaiting it gives the repositories."""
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


async def _run(repos: GraphRepos, raw: dict[str, Any]) -> tuple[set[str], list[str]]:
    resolved, warnings = await prepare_query(repos, raw, TODAY, scope=SCOPE)
    hits = await repos.nodes.search(
        scope=SCOPE, resolved=resolved, after=None, limit=100
    )
    return {hit.node.name for hit in hits}, [w.path for w in warnings]


@pytest.mark.parametrize(("label", "raw", "expected"), CASES, ids=[c[0] for c in CASES])
async def test_scenario(
    seed: Callable[[], Awaitable[GraphRepos]],
    label: str,
    raw: dict[str, Any],
    expected: set[str],
) -> None:
    """Each scenario gives the same answer on both adapters."""
    names, _ = await _run(await seed(), raw)
    assert names == expected


def test_connection_text_is_true_or_false() -> None:
    """`connections` is a yes or no, not any other value."""
    raw = _text("x")
    raw["where"]["children"][0]["connections"] = "yes"

    with pytest.raises(InvalidQueryError, match="true or false"):
        parse_query(raw)


async def test_a_count_to_one_item(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Connections to a named item are counted, not those to others."""
    repos = await seed()
    shop = next(
        hit.node.id
        for hit in await repos.nodes.search(
            scope=SCOPE,
            resolved=(await prepare_query(repos, {"v": 1}, TODAY, scope=SCOPE))[0],
            after=None,
            limit=100,
        )
        if hit.node.name == "shop"
    )
    raw = _counted(2, direction="out", mode="to", item=str(shop))

    names, _ = await _run(repos, raw)

    assert names == {"poster"}


async def test_a_count_of_a_type_that_ends_nowhere_is_zero(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """A direction no end of the type can take has no connections to count."""
    repos = await seed()

    at_most, _ = await _run(repos, _counted(1, op="lte", relationship="bought-from"))
    gone, _ = await _run(repos, _counted(1, op="lte", relationship="sold-to"))

    assert len(at_most) == 4
    assert gone == set()


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"count": -1}, "whole number from 0"),
        ({"count": True}, "whole number from 0"),
        ({"count": 2, "count_op": "more"}, "gte, lte or eq"),
        ({"count": 2, "same": "yes"}, "true or false"),
        ({"count": 2, "mode": "none"}, "one step away"),
        ({"count": 2, "depth": 2, "direction": "out"}, "one step away"),
        ({"count": 0, "same": True}, "at least 1"),
        ({"count": 2, "same": True, "mode": "to", "item": str(OWNER)}, "at least 1"),
        ({"count": None, "same": True}, "need a 'count'"),
        ({"count": None, "count_op": "lte"}, "need a 'count'"),
    ],
    ids=[
        "negative",
        "boolean",
        "unknown op",
        "same not boolean",
        "absent",
        "several steps",
        "same zero",
        "same to an item",
        "same alone",
        "op alone",
    ],
)
def test_counts_that_make_no_sense_are_refused(
    extra: dict[str, Any], message: str
) -> None:
    """A count needs a number, a known comparison and a single present step."""
    raw = _counted(2)
    raw["where"]["children"][0].update(extra)

    with pytest.raises(InvalidQueryError, match=message):
        parse_query(raw)


async def test_a_gone_field_is_named_where_it_is(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The warning points inside the connection's details."""
    _, paths = await _run(await seed(), _bought(_field("=", 1, "gone")))

    assert paths == ["where.children[0].details.children[0]"]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (_bought(_field(">", 1), relationship=None), "Choose a connection type"),
        (_bought(_field(">", 1), depth=2), "one step away"),
        (_bought({"kind": "name", "op": "~", "value": "x"}), "its own fields"),
        (_bought({**_field(">", 1), "type": "thing"}), "its own fields"),
    ],
    ids=["no type", "several steps", "not a field", "another type"],
)
def test_details_that_make_no_sense_are_refused(
    raw: dict[str, Any], message: str
) -> None:
    """Only the named connection type's fields can be filtered, one step away."""
    with pytest.raises(InvalidQueryError, match=message):
        parse_query(raw)


async def test_details_of_a_connection_type_that_is_gone_match_nothing(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The connection type is warned about; its fields are not looked for."""
    raw = _bought(_field(">", 1), relationship="sold-to")
    raw["where"]["children"][0]["details"]["children"][0]["type"] = "sold-to"

    names, paths = await _run(await seed(), raw)

    assert (names, paths) == (set(), ["where.children[0]"])


def test_renaming_a_connection_type_renames_it_in_saved_details() -> None:
    """A saved search keeps filtering on the same fields under the new name."""
    stored = _bought(_field(">", 1), _field("empty", key="note"))
    renamed = _bought(
        {**_field(">", 1), "type": "paid"},
        {**_field("empty", key="note"), "type": "paid"},
        relationship="paid",
    )

    assert rename_relationship(stored, "bought-from", "paid") == renamed
