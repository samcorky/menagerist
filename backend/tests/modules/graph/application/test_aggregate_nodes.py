import uuid
from datetime import date
from typing import Any

import pytest

from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.application.aggregate_nodes import (
    AggregateNodes,
    AggregateNodesQuery,
    AggregateNodesResult,
    AggregateOther,
)
from app.modules.graph.domain.aggregate import CurrencyValue, MeasureValue
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

ALICE = Actor(id=uuid.UUID(int=11), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=12), roles=frozenset({"member"}))

_MONEY = {
    "type": "object",
    "x-menagerist": {"kind": "money", "origin": {"preset": "p1"}},
}
FILM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "price": _MONEY,
        "rating": {"type": "number", "x-menagerist": {"kind": "rating"}},
        "seen": {"type": "string", "format": "date"},
        "format": {"type": "string", "enum": ["dvd", "bluray"]},
        "owned": {"type": "boolean"},
        "old": {"type": "number", "x-menagerist": {"archived": True}},
    },
}
BOOK: dict[str, Any] = {"type": "object", "properties": {"cost": _MONEY}}
EVERYTHING: dict[str, Any] = {"v": 1}
FILMS: dict[str, Any] = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "type", "in": ["film"]}]},
}


# Tags on three films: A has x and y, B has x, C has z.
TAGS: dict[str, list[str]] = {"A": ["x", "y"], "B": ["x"], "C": ["z"]}


def _gbp(value: float) -> dict[str, Any]:
    return {"value": value, "currency": "GBP"}


async def _world() -> AggregateNodes:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    for slug, schema, parent in (
        ("film", FILM, None),
        ("book", BOOK, None),
        ("documentary", None, "film"),
    ):
        await repos.node_types.add(
            NodeType.create(
                owner_id=ALICE.id,
                slug=slug,
                label=slug.title(),
                attributes_schema=schema,
                parent=parent,
            )
        )
    items: list[tuple[str, str, dict[str, Any]]] = [
        ("A", "film", {"price": _gbp(10), "rating": 4, "seen": "2020-01-05"}),
        ("B", "film", {"price": _gbp(20.5), "rating": 2, "owned": True}),
        ("C", "film", {"price": {"value": 5, "currency": "USD"}, "seen": "2019-12-31"}),
        ("D", "book", {"cost": _gbp(7)}),
        ("E", "film", {}),
        ("F", "documentary", {"price": _gbp(1.25), "rating": 4}),
    ]
    for name, type_slug, attributes in items:
        await repos.nodes.add(
            Node.create(
                owner_id=ALICE.id,
                name=name,
                type=type_slug,
                attributes=attributes,
                tags=TAGS.get(name, []),
            )
        )
    await repos.nodes.add(
        Node.create(
            owner_id=BOB.id, name="theirs", type="film", attributes={"price": _gbp(999)}
        )
    )
    return AggregateNodes(
        repos, InMemoryAccessGuard(), today=lambda: date(2026, 11, 28)
    )


async def _one(
    measure: dict[str, Any],
    query: dict[str, Any] = EVERYTHING,
    actor: Actor = ALICE,
) -> MeasureValue:
    use_case = await _world()
    result = await use_case.handle(
        AggregateNodesQuery(query=query, measures=[measure]), actor
    )
    return result.values[0]


def _money(*pairs: tuple[str, float]) -> MeasureValue:
    return MeasureValue(
        currencies=tuple(CurrencyValue(currency=c, value=v) for c, v in pairs)
    )


async def test_counts_the_items_the_query_matches() -> None:
    """A count with no field counts items, and the result says how many matched."""
    use_case = await _world()

    result = await use_case.handle(
        AggregateNodesQuery(query=FILMS, measures=[{"fn": "count"}]), ALICE
    )

    # The documentary is a film, so a type condition on film matches it too.
    assert result.items == 5
    assert result.values == [MeasureValue(value=5)]


async def test_totals_money_one_currency_at_a_time() -> None:
    """Amounts are never converted, so each currency has its own total."""
    value = await _one({"fn": "sum", "type": "film", "key": "price"})

    # The documentary is a subtype, so its price counts; Bob's does not.
    assert value == _money(("GBP", 31.75), ("USD", 5))


async def test_a_saved_field_totals_across_types_and_keys() -> None:
    """Every type field copied from the saved field is read, whatever its key."""
    value = await _one({"fn": "sum", "origin": "p1"})

    assert value == _money(("GBP", 38.75), ("USD", 5))


async def test_the_query_narrows_what_is_totalled() -> None:
    """Only the items the query matches are read."""
    value = await _one({"fn": "sum", "type": "film", "key": "price"}, FILMS)

    assert value == _money(("GBP", 31.75), ("USD", 5))
    books = {
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "type", "in": ["book"]}]},
    }
    assert await _one({"fn": "sum", "type": "film", "key": "price"}, books) == _money()


async def test_averages_only_the_items_that_have_a_value() -> None:
    """Items with no rating are not counted as zero."""
    value = await _one({"fn": "avg", "type": "film", "key": "rating"})

    assert value == MeasureValue(value=3.333333)


@pytest.mark.parametrize(
    ("measure", "expected"),
    [
        ({"fn": "min", "type": "film", "key": "rating"}, 2),
        ({"fn": "max", "type": "film", "key": "rating"}, 4),
        ({"fn": "sum", "type": "film", "key": "rating"}, 10),
        ({"fn": "count", "type": "film", "key": "rating"}, 3),
        ({"fn": "distinct", "type": "film", "key": "rating"}, 2),
        ({"fn": "min", "type": "film", "key": "seen"}, "2019-12-31"),
        ({"fn": "max", "type": "film", "key": "seen"}, "2020-01-05"),
        ({"fn": "count", "type": "film", "key": "owned"}, 1),
        ({"fn": "distinct", "type": "film", "key": "seen"}, 2),
    ],
)
async def test_reads_each_kind_of_field(
    measure: dict[str, Any], expected: float | str
) -> None:
    """Numbers, dates and yes/no values each answer the functions that fit them."""
    value = await _one(measure)

    assert value.value == expected


async def test_money_has_its_own_minimum_and_count_of_amounts() -> None:
    """Min and max are per currency; a count is of the items that have a price."""
    use_case = await _world()

    result = await use_case.handle(
        AggregateNodesQuery(
            measures=[
                {"fn": "min", "type": "film", "key": "price"},
                {"fn": "max", "type": "film", "key": "price"},
                {"fn": "count", "type": "film", "key": "price"},
            ]
        ),
        ALICE,
    )

    assert result.values == [
        _money(("GBP", 1.25), ("USD", 5)),
        _money(("GBP", 20.5), ("USD", 5)),
        MeasureValue(value=4),
    ]


async def test_no_value_to_read_gives_none_not_zero() -> None:
    """An average of nothing is no number; a count of nothing is 0."""
    nothing = {
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "type", "in": ["book"]}]},
    }

    average = await _one({"fn": "avg", "type": "film", "key": "rating"}, nothing)
    count = await _one({"fn": "count", "type": "film", "key": "rating"}, nothing)

    assert average == MeasureValue(value=None)
    assert count == MeasureValue(value=0)


async def test_aggregates_only_the_actors_own_items_and_types() -> None:
    """Bob's items are his alone, and Alice's item types are not his to read."""
    use_case = await _world()

    result = await use_case.handle(
        AggregateNodesQuery(
            measures=[{"fn": "count"}, {"fn": "sum", "type": "film", "key": "price"}]
        ),
        BOB,
    )

    assert result.items == 1
    assert result.values == [MeasureValue(value=1), MeasureValue()]
    assert [w.path for w in result.warnings] == ["measures[1]"]


async def test_a_field_that_is_gone_is_a_warning_with_no_value() -> None:
    """An archived or missing field matches nothing, as in a search."""
    use_case = await _world()

    result = await use_case.handle(
        AggregateNodesQuery(
            measures=[
                {"fn": "sum", "type": "film", "key": "old"},
                {"fn": "sum", "type": "film", "key": "price"},
                {"fn": "sum", "origin": "nope"},
            ]
        ),
        ALICE,
    )

    assert result.values[0] == MeasureValue()
    assert result.values[2] == MeasureValue()
    assert [w.path for w in result.warnings] == ["measures[0]", "measures[2]"]


@pytest.mark.parametrize(
    ("measure", "path", "message"),
    [
        ({"fn": "sum", "type": "film", "key": "seen"}, "measures[0]", "cannot read"),
        ({"fn": "sum", "type": "film", "key": "format"}, "measures[0]", "cannot read"),
        ({"fn": "avg", "type": "film", "key": "owned"}, "measures[0]", "cannot read"),
        ({"fn": "sum"}, "measures[0]", "needs a field"),
        ({"fn": "median", "key": "x", "type": "film"}, "measures[0]", "`fn` is one of"),
        ({"fn": "sum", "type": "film"}, "measures[0]", "needs both"),
        ({"fn": "sum", "origin": "p1", "key": "x"}, "measures[0]", "not both"),
        ({"fn": "sum", "type": "film", "key": ""}, "measures[0]", "non-empty"),
        (
            {"fn": "sum", "type": "film", "key": "price", "x": 1},
            "measures[0]",
            "Unknown",
        ),
    ],
)
async def test_refuses_a_measure_that_does_not_fit(
    measure: dict[str, Any], path: str, message: str
) -> None:
    """A malformed measure, or a function the field's kind cannot answer, is a 400."""
    use_case = await _world()

    with pytest.raises(InvalidQueryError, match=message) as raised:
        await use_case.handle(AggregateNodesQuery(measures=[measure]), ALICE)

    assert raised.value.path == path


@pytest.mark.parametrize("measures", [[], [{"fn": "count"}] * 11, ["sum"]])
async def test_refuses_no_measures_too_many_or_a_non_object(
    measures: list[object],
) -> None:
    """One to ten measures, each an object."""
    use_case = await _world()

    with pytest.raises(InvalidQueryError):
        await use_case.handle(AggregateNodesQuery(measures=measures), ALICE)


async def test_refuses_a_saved_field_of_mixed_kinds() -> None:
    """One answer cannot be both a total and a text count, so the kinds must agree."""
    use_case = await _world()
    use_case._repos.node_types  # noqa: B018 - the world holds its repos
    repos = use_case._repos
    await repos.node_types.add(
        NodeType.create(
            owner_id=ALICE.id,
            slug="game",
            label="Game",
            attributes_schema={
                "type": "object",
                "properties": {
                    "label": {
                        "type": "string",
                        "x-menagerist": {"origin": {"preset": "p1"}},
                    }
                },
            },
        )
    )

    with pytest.raises(InvalidQueryError, match="different kinds"):
        await use_case.handle(
            AggregateNodesQuery(measures=[{"fn": "count", "origin": "p1"}]), ALICE
        )


async def test_a_bad_query_is_refused_like_a_search_refuses_it() -> None:
    """The query goes through the search parser."""
    use_case = await _world()

    with pytest.raises(InvalidQueryError):
        await use_case.handle(
            AggregateNodesQuery(query={"v": 9}, measures=[{"fn": "count"}]), ALICE
        )


async def _grouped(
    group_by: dict[str, Any],
    measures: list[dict[str, Any]] | None = None,
    use_case: AggregateNodes | None = None,
) -> AggregateNodesResult:
    use_case = use_case or await _world()
    return await use_case.handle(
        AggregateNodesQuery(measures=measures or [{"fn": "count"}], group_by=group_by),
        ALICE,
    )


async def test_without_group_by_there_are_no_groups() -> None:
    """The answer is the same shape as before when no grouping is asked for."""
    result = await _grouped({"by": "type"})
    plain = await (await _world()).handle(
        AggregateNodesQuery(measures=[{"fn": "count"}]), ALICE
    )

    assert plain.groups is None
    assert plain.other is None
    assert result.items == plain.items


async def test_groups_by_type_with_each_types_label() -> None:
    """Items split by type, in key order, Bob's film left out."""
    result = await _grouped({"by": "type"})

    assert result.groups is not None
    assert [(g.key, g.label, g.count) for g in result.groups] == [
        ("book", "Book", 1),
        ("documentary", "Documentary", 1),
        ("film", "Film", 4),
    ]
    assert result.other is None


async def test_groups_hold_money_per_currency() -> None:
    """Each group's money is totalled in its own currencies, never converted."""
    result = await _grouped(
        {"by": "type"}, [{"fn": "sum", "type": "film", "key": "price"}]
    )

    assert result.groups is not None
    by_key = {g.key: g.values[0] for g in result.groups}
    assert by_key["film"] == _money(("GBP", 30.5), ("USD", 5))
    assert by_key["documentary"] == _money(("GBP", 1.25))
    assert by_key["book"] == MeasureValue()


async def test_groups_by_a_field_with_the_rest_unset() -> None:
    """Items without a value, or of a type without the field, are in the unset group."""
    result = await _grouped({"by": "field", "type": "film", "key": "owned"})

    assert result.groups is not None
    assert [(g.key, g.label, g.count) for g in result.groups] == [
        ("true", "true", 1),
        (None, "Unset", 5),
    ]


async def test_an_item_with_two_tags_is_in_both_groups() -> None:
    """Group sizes can add up to more than the items matched."""
    result = await _grouped({"by": "tag"})

    assert result.groups is not None
    assert [(g.key, g.count) for g in result.groups] == [
        ("x", 2),
        ("y", 1),
        ("z", 1),
        (None, 3),
    ]
    assert result.groups[-1].label == "No tag"
    assert sum(g.count for g in result.groups) > result.items


def test_the_empty_group_is_named_for_what_it_lacks_on_every_axis() -> None:
    """A missing tag, type or connection reads as such; a field is just unset."""
    from typing import get_args

    from app.modules.graph.application.aggregate_nodes import UNSET_LABELS
    from app.modules.graph.domain.aggregate import GroupAxis

    assert set(UNSET_LABELS) == set(get_args(GroupAxis.__value__))
    assert UNSET_LABELS == {
        "tag": "No tag",
        "type": "No item type",
        "related": "Not connected",
        "connection": "No connection type",
        "field": "Unset",
    }


async def test_the_limit_leaves_the_rest_in_other() -> None:
    """The biggest groups are shown; `other` has the rest, each item once."""
    result = await _grouped(
        {"by": "tag", "order": "count", "limit": 1},
        [{"fn": "sum", "type": "film", "key": "price"}],
    )

    assert result.groups is not None
    assert [(g.key, g.label, g.count) for g in result.groups] == [(None, "No tag", 3)]
    assert result.other == AggregateOther(
        groups=3, count=3, values=[_money(("GBP", 30.5), ("USD", 5))]
    )


async def test_can_order_by_a_measure() -> None:
    """Groups run high to low by the chosen measure."""
    result = await _grouped(
        {"by": "type", "order": "measure", "measure": 1},
        [{"fn": "count"}, {"fn": "avg", "type": "film", "key": "rating"}],
    )

    assert result.groups is not None
    # Film averages 3, the documentary 4, and a book has no rating.
    assert [g.key for g in result.groups] == ["documentary", "film", "book"]


async def test_a_missing_measure_is_empty_in_every_group() -> None:
    """A measure whose field is gone has an empty value in each group."""
    result = await _grouped(
        {"by": "type"}, [{"fn": "count"}, {"fn": "sum", "type": "film", "key": "gone"}]
    )

    assert result.groups is not None
    assert all(g.values[1] == MeasureValue() for g in result.groups)
    assert [g.values[0] for g in result.groups] == [
        MeasureValue(value=1),
        MeasureValue(value=1),
        MeasureValue(value=4),
    ]


async def test_a_grouping_field_that_is_gone_warns_and_has_no_groups() -> None:
    """A field removed from its type warns at `group_by` instead of failing."""
    result = await _grouped({"by": "field", "type": "film", "key": "gone"})

    assert result.groups == []
    assert [(w.path, w.message) for w in result.warnings] == [
        ("group_by", "That field no longer exists.")
    ]


@pytest.mark.parametrize(
    ("group_by", "match"),
    [
        ({"by": "field", "type": "film", "key": "price"}, "money field"),
        ({"by": "field", "type": "film", "key": "rating"}, "rating field"),
        ({"by": "field", "origin": "p1"}, "different kinds|money field"),
        ({"by": "type", "order": "measure", "measure": 3}, "no measure 3"),
        ({"by": "type", "order": "measure", "measure": 1}, "money"),
        ({"by": "nonsense"}, "`by`"),
    ],
)
async def test_refuses_a_grouping_that_cannot_work(
    group_by: dict[str, Any], match: str
) -> None:
    """A field that cannot name a group, a bad order or a bad shape is a 400."""
    use_case = await _world()

    with pytest.raises(InvalidQueryError, match=match):
        await use_case.handle(
            AggregateNodesQuery(
                measures=[
                    {"fn": "count"},
                    {"fn": "sum", "type": "film", "key": "price"},
                ],
                group_by=group_by,
            ),
            ALICE,
        )


async def test_a_grouping_only_covers_the_actors_items() -> None:
    """Bob's one film is in none of Alice's groups."""
    use_case = await _world()

    result = await use_case.handle(
        AggregateNodesQuery(measures=[{"fn": "count"}], group_by={"by": "type"}),
        BOB,
    )

    assert result.groups is not None
    assert [(g.key, g.count) for g in result.groups] == [("film", 1)]


async def test_refuses_to_group_by_a_saved_field_of_mixed_kinds() -> None:
    """The groups of one saved field must all be named the same way."""
    use_case = await _world()
    await use_case._repos.node_types.add(
        NodeType.create(
            owner_id=ALICE.id,
            slug="game",
            label="Game",
            attributes_schema={
                "type": "object",
                "properties": {
                    "label": {
                        "type": "string",
                        "x-menagerist": {"origin": {"preset": "p1"}},
                    }
                },
            },
        )
    )

    with pytest.raises(InvalidQueryError, match="different kinds"):
        await use_case.handle(
            AggregateNodesQuery(
                measures=[{"fn": "count"}], group_by={"by": "field", "origin": "p1"}
            ),
            ALICE,
        )


async def test_type_groups_sort_by_the_label_shown() -> None:
    """Ordering by key follows the type's label, not its slug."""
    use_case = await _world()
    repos = use_case._repos
    for slug, label in (("aaa", "Zine"), ("zzz", "Album")):
        await repos.node_types.add(
            NodeType.create(owner_id=ALICE.id, slug=slug, label=label)
        )
        await repos.nodes.add(
            Node.create(owner_id=ALICE.id, name=slug, type=slug, attributes={})
        )

    result = await use_case.handle(
        AggregateNodesQuery(measures=[{"fn": "count"}], group_by={"by": "type"}),
        ALICE,
    )

    assert result.groups is not None
    assert [g.label for g in result.groups][:2] == ["Album", "Book"]
    assert [g.label for g in result.groups].index("Album") < [
        g.label for g in result.groups
    ].index("Zine")


async def test_counts_the_items_with_and_without_a_place() -> None:
    """Without counts only the items of the types that have the field."""
    use_case = await _world()
    await use_case._repos.node_types.add(
        NodeType.create(
            owner_id=ALICE.id,
            slug="shop",
            label="Shop",
            attributes_schema={
                "type": "object",
                "properties": {
                    "at": {"type": "object", "x-menagerist": {"kind": "location"}}
                },
            },
        )
    )
    for name, attributes in (("here", {"at": {"lat": 1, "lon": 2}}), ("nowhere", {})):
        await use_case._repos.nodes.add(
            Node.create(
                owner_id=ALICE.id, name=name, type="shop", attributes=attributes
            )
        )

    found = await use_case.handle(
        AggregateNodesQuery(
            query=EVERYTHING,
            measures=[
                {"fn": fn, "type": "shop", "key": "at"} for fn in ("count", "missing")
            ],
        ),
        ALICE,
    )

    assert [value.value for value in found.values] == [1, 1]


async def test_counts_and_groups_places_by_their_country() -> None:
    """Places with no country stated are in the unknown group."""
    use_case = await _world()
    await use_case._repos.node_types.add(
        NodeType.create(
            owner_id=ALICE.id,
            slug="shop",
            label="Shop",
            attributes_schema={
                "type": "object",
                "properties": {
                    "at": {"type": "object", "x-menagerist": {"kind": "location"}}
                },
            },
        )
    )
    for name, country in (("a", "France"), ("b", "France"), ("c", None)):
        place = {"lat": 1, "lon": 2} | ({"country": country} if country else {})
        await use_case._repos.nodes.add(
            Node.create(
                owner_id=ALICE.id, name=name, type="shop", attributes={"at": place}
            )
        )
    field = {"type": "shop", "key": "at"}

    found = await use_case.handle(
        AggregateNodesQuery(
            query={
                "v": 1,
                "where": {"op": "and", "children": [{"kind": "type", "in": ["shop"]}]},
            },
            measures=[{"fn": "distinct", **field}, {"fn": "count", **field}],
            group_by={"by": "field", "part": "country", **field},
        ),
        ALICE,
    )

    assert [value.value for value in found.values] == [1, 3]
    assert found.groups is not None
    assert sorted((g.label, g.count) for g in found.groups) == [
        ("France", 2),
        ("Unknown", 1),
    ]
    with pytest.raises(InvalidQueryError, match="by its `part`"):
        await use_case.handle(
            AggregateNodesQuery(
                measures=[{"fn": "count"}], group_by={"by": "field", **field}
            ),
            ALICE,
        )


@pytest.mark.parametrize(
    "grouping",
    [
        {"by": "field", "type": "film", "key": "format", "part": "country"},
        {"by": "type", "part": "country"},
        {"by": "field", "type": "film", "key": "format", "part": "street"},
    ],
)
async def test_refuses_a_part_of_what_is_no_location(
    grouping: dict[str, str],
) -> None:
    """Only a location has a country."""
    use_case = await _world()

    with pytest.raises(InvalidQueryError):
        await use_case.handle(
            AggregateNodesQuery(measures=[{"fn": "count"}], group_by=grouping), ALICE
        )
