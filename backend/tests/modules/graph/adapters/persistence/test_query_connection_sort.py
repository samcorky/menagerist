"""Sorting items by a field of their connections: one world, both adapters."""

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
from app.modules.graph.application.prepare_query import (
    prepare_edge_query,
    prepare_query,
)
from app.modules.graph.application.search_nodes import check_cursor_types
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import (
    Cursor,
    FieldKey,
    InvalidQueryError,
    SortKey,
    parse_query,
    rename_relationship,
)
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=501)
TODAY = date(2026, 12, 29)
SCOPE = ContentFilter.of(OWNER)

_SCHEMA = {
    "type": "object",
    "properties": {
        "signed_on": {"type": "string", "format": "date"},
        "fee": {"type": "number"},
        "venue": {"type": "string"},
        "where": {"type": "object", "x-menagerist": {"kind": "location"}},
    },
}

# item, person, connection type, its fields
EDGES: list[tuple[str, str, str, dict[str, Any]]] = [
    (
        "alpha",
        "ann",
        "signed-by",
        {"signed_on": "2020-05-01", "fee": 10, "venue": "Leeds"},
    ),
    (
        "alpha",
        "bob",
        "signed-by",
        {"signed_on": "2023-01-01", "fee": 50, "venue": "york"},
    ),
    (
        "beta",
        "ann",
        "signed-by",
        {"signed_on": "2021-01-01", "fee": 20, "venue": "Bath"},
    ),
    # A subtype's connections count as the parent's.
    ("gamma", "bob", "signed-again", {"signed_on": "2019-07-07", "fee": 5}),
    # Set on another type of connection, or not set: neither counts.
    ("delta", "ann", "met", {"signed_on": "1999-01-01"}),
    ("delta", "ann", "signed-by", {}),
]
SIGNATURES = ("alpha", "beta", "gamma", "delta", "eps")
PEOPLE = ("ann", "bob")
# Bob is an author, a kind of person; both have the person's fields.
BORN = {"ann": "1960-02-02", "bob": "1950-03-03"}
_PERSON = {
    "type": "object",
    "properties": {
        "born": {"type": "string", "format": "date"},
        "tally": {
            "x-menagerist": {
                "kind": "computed",
                "result": "number",
                "expression": {
                    "v": 1,
                    "expr": {"op": "literal", "type": "number", "value": 1},
                },
            }
        },
        "where": {"type": "object", "x-menagerist": {"kind": "location"}},
    },
}


async def _seed(repos: GraphRepos) -> None:
    await repos.node_types.add(
        NodeType.create(owner_id=OWNER, slug="signature", label="Signature")
    )
    await repos.node_types.add(
        NodeType.create(
            owner_id=OWNER, slug="person", label="Person", attributes_schema=_PERSON
        )
    )
    await repos.node_types.add(
        NodeType.create(owner_id=OWNER, slug="author", label="Author", parent="person")
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER,
            slug="signed-by",
            label="Signed by",
            attributes_schema=_SCHEMA,
        )
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER,
            slug="signed-again",
            label="Signed again",
            parent="signed-by",
        )
    )
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=OWNER, slug="met", label="Met", attributes_schema=_SCHEMA
        )
    )
    ids: dict[str, uuid.UUID] = {}
    for name in (*SIGNATURES, *PEOPLE):
        node = Node.create(
            owner_id=OWNER,
            name=name,
            type={"ann": "person", "bob": "author"}.get(name, "signature"),
            attributes={"born": BORN[name]} if name in BORN else None,
        )
        await repos.nodes.add(node)
        ids[name] = node.id
    for item, person, relationship, attributes in EDGES:
        await repos.edges.add(
            Edge.create(
                owner_id=OWNER,
                source_id=ids[item],
                target_id=ids[person],
                type=relationship,
                attributes=attributes,
            )
        )
    # A deleted connection, and one to a deleted item, are not read.
    gone = Edge.create(
        owner_id=OWNER,
        source_id=ids["eps"],
        target_id=ids["ann"],
        type="signed-by",
        attributes={"signed_on": "1990-01-01"},
    )
    gone.soft_delete()
    await repos.edges.add(gone)
    zed = Node.create(owner_id=OWNER, name="zed", type="person")
    zed.soft_delete()
    await repos.nodes.add(zed)
    await repos.edges.add(
        Edge.create(
            owner_id=OWNER,
            source_id=ids["delta"],
            target_id=zed.id,
            type="signed-by",
            attributes={"signed_on": "1980-01-01"},
        )
    )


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


def _sorted(
    of: str,
    key: str = "signed_on",
    direction: str = "asc",
    relationship: str = "signed-by",
) -> dict[str, Any]:
    return {
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "type", "in": [of]}]},
        "sort": [
            {
                "by": "connection_field",
                "type": relationship,
                "key": key,
                "dir": direction,
            }
        ],
    }


def _linked(
    of: str = "person", key: str = "born", direction: str = "asc"
) -> dict[str, Any]:
    raw = _sorted("signature", direction=direction)
    raw["sort"][0] = {
        "by": "linked_field",
        "relationship": "signed-by",
        "type": of,
        "key": key,
        "dir": direction,
    }
    return raw


async def _run(
    repos: GraphRepos, raw: dict[str, Any], *, limit: int = 100
) -> tuple[list[str], list[str]]:
    resolved, warnings = await prepare_query(repos, raw, TODAY, scope=SCOPE)
    names: list[str] = []
    after: Cursor | None = None
    while True:
        hits = await repos.nodes.search(
            scope=SCOPE, resolved=resolved, after=after, limit=limit
        )
        names += [hit.node.name for hit in hits]
        if len(hits) < limit:
            return names, [w.message for w in warnings]
        last = hits[-1]
        after = Cursor(sort_values=last.sort_values, id=last.node.id)


CASES: list[tuple[str, dict[str, Any], list[str]]] = [
    (
        "the earliest date counts, ascending",
        _sorted("signature"),
        ["gamma", "alpha", "beta", "delta", "eps"],
    ),
    (
        "the latest date counts, descending",
        _sorted("signature", direction="desc"),
        ["alpha", "beta", "gamma", "delta", "eps"],
    ),
    (
        "connections count at either end",
        _sorted("person", key="venue"),
        ["ann", "bob"],
    ),
    (
        "either end, latest first",
        _sorted("person", key="venue", direction="desc"),
        ["bob", "ann"],
    ),
    (
        "a number",
        _sorted("signature", key="fee"),
        ["gamma", "alpha", "beta", "delta", "eps"],
    ),
    (
        "text ignores case",
        _sorted("signature", key="venue"),
        ["beta", "alpha", "gamma", "delta", "eps"],
    ),
    (
        "a subtype reads only its own connections",
        _sorted("signature", direction="desc", relationship="signed-again"),
        ["gamma", "alpha", "beta", "delta", "eps"],
    ),
    (
        "the far item's field, earliest first",
        _linked(),
        ["alpha", "gamma", "beta", "delta", "eps"],
    ),
    (
        "the far item's field, latest first",
        _linked(direction="desc"),
        ["alpha", "beta", "delta", "gamma", "eps"],
    ),
    (
        "only far items of a subtype",
        _linked("author"),
        ["alpha", "gamma", "beta", "delta", "eps"],
    ),
    (
        "only far items of a subtype, latest first",
        _linked("author", direction="desc"),
        ["alpha", "gamma", "beta", "delta", "eps"],
    ),
]


@pytest.mark.parametrize(("label", "raw", "expected"), CASES, ids=[c[0] for c in CASES])
async def test_scenario(
    seed: Callable[[], Awaitable[GraphRepos]],
    label: str,
    raw: dict[str, Any],
    expected: list[str],
) -> None:
    """Each order is the same on both adapters."""
    names, warnings = await _run(await seed(), raw)
    assert (names, warnings) == (expected, [])


async def test_items_with_nothing_to_sort_by_follow_the_next_key(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Ties, the items never signed among them, are broken by the key after it."""
    raw = _sorted("signature")
    raw["sort"].append({"by": "name", "dir": "desc"})

    names, warnings = await _run(await seed(), raw)

    assert (names, warnings) == (["gamma", "alpha", "beta", "eps", "delta"], [])


@pytest.mark.parametrize("direction", ["asc", "desc"])
async def test_paging_gives_the_unpaged_order(
    seed: Callable[[], Awaitable[GraphRepos]], direction: str
) -> None:
    """A page ends on a value or on an item with none, and the next carries on."""
    repos = await seed()
    raw = _sorted("signature", direction=direction)

    whole, _ = await _run(repos, raw)
    paged, _ = await _run(repos, raw, limit=2)

    assert paged == whole


async def test_a_connection_type_that_is_gone_warns_and_sorts_nothing(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Every item has nothing to sort by, so they come in the order they were added."""
    names, warnings = await _run(
        await seed(), _sorted("signature", relationship="sold")
    )

    assert names == list(SIGNATURES)
    assert warnings == ["The connection type 'sold' no longer exists."]


async def test_a_field_that_is_gone_warns_and_sorts_nothing(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The type is still there, its field is not."""
    names, warnings = await _run(await seed(), _sorted("signature", key="gone"))

    assert names == list(SIGNATURES)
    assert len(warnings) == 1


async def test_a_field_that_cannot_be_sorted_is_refused(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """A place has no order of its own."""
    repos = await seed()

    with pytest.raises(InvalidQueryError, match="cannot be sorted on"):
        await prepare_query(
            repos, _sorted("signature", key="where"), TODAY, scope=SCOPE
        )


async def test_a_search_of_connections_refuses_it(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """Connections sort by their own fields, not their connections'."""
    repos = await seed()
    raw = {"v": 1, "sort": _sorted("signature")["sort"]}

    with pytest.raises(InvalidQueryError, match="Connections sort by"):
        await prepare_edge_query(repos, raw, TODAY, scope=SCOPE)


def test_it_names_the_connection_type_and_field() -> None:
    """Both are needed, and nothing else is taken."""
    raw = _sorted("signature")
    raw["sort"][0]["lat"] = 1

    with pytest.raises(InvalidQueryError, match="Unknown key: 'lat'"):
        parse_query(raw)


def test_renaming_a_connection_type_renames_it_in_a_saved_sort() -> None:
    """A saved search keeps the same order under the new name."""
    renamed = rename_relationship(_sorted("signature"), "signed-by", "autographed")
    linked = rename_relationship(_linked(), "signed-by", "autographed")

    assert renamed == _sorted("signature", relationship="autographed")
    assert linked["sort"][0]["relationship"] == "autographed"


async def test_a_far_field_whose_connection_type_is_gone_sorts_nothing(
    seed: Callable[[], Awaitable[GraphRepos]],
) -> None:
    """The item type is still there, the connection type is not."""
    raw = _linked()
    raw["sort"][0]["relationship"] = "sold"

    names, warnings = await _run(await seed(), raw)

    assert names == list(SIGNATURES)
    assert warnings == ["The connection type 'sold' no longer exists."]


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("tally", "computed field 'tally' of a connected item"),
        ("where", "cannot be sorted on"),
    ],
)
async def test_far_fields_that_cannot_be_sorted_are_refused(
    seed: Callable[[], Awaitable[GraphRepos]], key: str, message: str
) -> None:
    """A computed value belongs to the item listed; a place has no order."""
    repos = await seed()

    with pytest.raises(InvalidQueryError, match=message):
        await prepare_query(repos, _linked(key=key), TODAY, scope=SCOPE)


def test_a_far_field_names_its_connection_type() -> None:
    """The connection type is needed as well as the item type and field."""
    raw = _linked()
    del raw["sort"][0]["relationship"]

    with pytest.raises(InvalidQueryError, match="relationship"):
        parse_query(raw)


def test_a_cursor_is_checked_against_the_connection_field() -> None:
    """A date sorts as text, so a number where one belongs is not a valid cursor."""
    key = SortKey(by="connection_field", type="signed-by", key="signed_on")
    kinds: dict[FieldKey, str] = {("signed-by", "signed_on", None): "date"}
    cursor = Cursor(sort_values=(12.0,), id=uuid.uuid7())

    check_cursor_types(
        Cursor(sort_values=("2020-01-01",), id=uuid.uuid7()), (key,), {}, kinds
    )
    with pytest.raises(InvalidQueryError, match="Not a valid cursor"):
        check_cursor_types(cursor, (key,), {}, kinds)
    with pytest.raises(InvalidQueryError, match="Not a valid cursor"):
        check_cursor_types(cursor, (key,), {})
