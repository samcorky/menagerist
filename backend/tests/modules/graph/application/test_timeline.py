"""Whose dates a timeline has, and from which fields."""

import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application import timeline
from app.modules.graph.application.schema_meta import highlighted_values
from app.modules.graph.application.timeline import (
    ChosenField,
    ListTimeline,
    ListTimelineConnections,
    ListTimelineConnectionsQuery,
    ListTimelineLanes,
    ListTimelineLanesQuery,
    ListTimelineQuery,
    ListUndated,
    ListUndatedQuery,
    SummariseTimeline,
    SummariseTimelineLanes,
    SummariseTimelineLanesQuery,
    SummariseTimelineQuery,
    TimelineBands,
    TimelineLanes,
    TimelinePage,
    TimelineSummary,
    UndatedPage,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.domain.timeline import (
    ConnectionKind,
    DateOn,
    LaneFilter,
    Span,
    TimelineScale,
)
from app.modules.graph.ports.item_covers import CoverThumbnail
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN
from app.shared_kernel.paging import Cursor, InvalidCursorError, SortOrder

if TYPE_CHECKING:
    from collections.abc import Sequence

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))


def _date(kind: str = "partialdate", **meta: object) -> dict[str, Any]:
    return {"type": "string", "x-menagerist": {"kind": kind, **meta}}


FILM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "released": _date(),
        "sold": _date(archived=True),
        "tagline": {"type": "string"},
        "shown": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "on": {**_date("date"), "title": "On"},
                    "where": {"type": "string"},
                },
            },
            "title": "Shown",
        },
    },
}
_SHOWN_WHERE = {"key": "shown", "column": "where"}
SIGNED: dict[str, Any] = {
    "type": "object",
    "properties": {"signed_on": {**_date(), "title": "Signed on"}},
}


class _Covers:
    async def thumbnails(
        self, item_ids: Sequence[uuid.UUID], _actor: object
    ) -> dict[uuid.UUID, CoverThumbnail]:
        return {i: CoverThumbnail(url=f"/thumb/{i}") for i in item_ids}


class World:
    """An in-memory graph of the person's, and its timeline."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()

    async def types(self) -> None:
        """Films with dates, a subtype of them, and a signature with one."""
        for slug, parent, schema in (
            ("film", None, FILM),
            ("short", "film", None),
        ):
            await self.repos.node_types.add(
                NodeType.create(
                    owner_id=ME.id,
                    slug=slug,
                    label=slug.title(),
                    parent=parent,
                    attributes_schema=schema,
                )
            )
        await self.repos.edge_types.add(
            EdgeType.create(
                owner_id=ME.id,
                slug="signed-by",
                label="Signed by",
                attributes_schema=SIGNED,
            )
        )

    async def item(self, name: str, kind: str = "film", **attributes: object) -> Node:
        """Add an item."""
        node = Node.create(owner_id=ME.id, name=name, type=kind, attributes=attributes)
        await self.repos.nodes.add(node)
        return node

    async def signed(self, item: Node, person: Node, when: str) -> Edge:
        """Connect an item to who signed it, and when."""
        edge = Edge.create(
            owner_id=ME.id,
            source_id=item.id,
            target_id=person.id,
            type="signed-by",
            attributes={"signed_on": when},
        )
        await self.repos.edges.add(edge)
        return edge

    async def list(self, *, covers: bool = False, **options: Any) -> TimelinePage:  # noqa: ANN401
        """Ask for a page of events."""
        use_case = ListTimeline(
            self.repos,
            InMemoryAccessGuard(),
            item_covers=_Covers() if covers else None,  # type: ignore[arg-type]
        )
        return await use_case.handle(
            ListTimelineQuery(**{"query": {"v": 1}, **options}), ME
        )

    async def summary(self, **options: Any) -> TimelineSummary:  # noqa: ANN401
        """Ask how the events are spread."""
        return await SummariseTimeline(self.repos, InMemoryAccessGuard()).handle(
            SummariseTimelineQuery(**{"query": {"v": 1}, **options}), ME
        )

    async def lanes(self, **options: Any) -> TimelineLanes:  # noqa: ANN401
        """Ask which lanes there are."""
        return await ListTimelineLanes(self.repos, InMemoryAccessGuard()).handle(
            ListTimelineLanesQuery(**{"query": {"v": 1}, **options}), ME
        )

    async def bands(self, **options: Any) -> TimelineBands:  # noqa: ANN401
        """Ask how each band's events are spread."""
        return await SummariseTimelineLanes(self.repos, InMemoryAccessGuard()).handle(
            SummariseTimelineLanesQuery(**{"query": {"v": 1}, **options}), ME
        )

    async def undated(self, **options: Any) -> UndatedPage:  # noqa: ANN401
        """Ask for the items with no date."""
        return await ListUndated(self.repos, InMemoryAccessGuard()).handle(
            ListUndatedQuery(**{"query": {"v": 1}, **options}), ME
        )


@pytest.fixture
async def world() -> World:
    """An empty library with its types."""
    made = World()
    await made.types()
    return made


def _dates(page: TimelinePage) -> list[str]:
    return [event.value for event in page.events]


async def test_every_live_date_field_counts(world: World) -> None:
    """A subtype's inherited ones and a table's columns, but not a removed field."""
    await world.item(
        "Alien",
        released="1979",
        sold="1990",
        tagline="1991",
        shown=[{"on": "1980-01-02", "where": "1992"}],
    )
    await world.item("Short", "short", released="1985")

    assert _dates(await world.list()) == ["1979", "1980-01-02", "1985"]
    fields = {(f.on, f.type, f.key, f.sub_key) for f in (await world.summary()).fields}
    assert fields == {
        (DateOn.ITEM, "film", "released", ""),
        (DateOn.ITEM, "film", "shown", "on"),
        (DateOn.ITEM, "short", "released", ""),
        (DateOn.ITEM, "short", "shown", "on"),
        (DateOn.CONNECTION, "signed-by", "signed_on", ""),
    }


async def test_one_field_can_be_chosen(world: World) -> None:
    """On whichever types have it."""
    film = await world.item("Alien", released="1979", shown=[{"on": "1980-01-02"}])
    await world.signed(film, await world.item("Ridley"), "2001")

    async def only(on: DateOn, key: str, sub_key: str = "") -> list[str]:
        chosen = ChosenField(on=on, key=key, sub_key=sub_key)
        return _dates(await world.list(field=chosen))

    assert await only(DateOn.ITEM, "released") == ["1979"]
    assert await only(DateOn.ITEM, "shown", "on") == ["1980-01-02"]
    assert await only(DateOn.CONNECTION, "signed_on") == ["2001"]
    assert await only(DateOn.ITEM, "signed_on") == []


async def test_the_fields_to_choose_from_are_all_there_whichever_is(
    world: World,
) -> None:
    """With what people call them, a table's by both names."""
    chosen = ChosenField(on=DateOn.CONNECTION, key="signed_on")
    fields = (await world.summary(field=chosen)).fields
    assert {f.label for f in fields if f.type != "short"} == {
        "released",
        "Shown: On",
        "Signed on",
    }


async def test_an_event_says_what_its_date_is_called(world: World) -> None:
    """By the type, or by the item for a field that it alone has."""
    own = {
        "type": "object",
        "properties": {
            "restored": {
                "type": "string",
                "title": "Restored",
                "x-menagerist": {"kind": "date"},
            }
        },
    }
    poster = Node.create(
        owner_id=ME.id,
        name="Poster",
        attributes={"restored": "2020-05-01"},
        extra_schema=own,
    )
    await world.repos.nodes.add(poster)
    await world.signed(poster, await world.item("Ridley"), "2001")

    async def labels(**options: Any) -> list[str]:  # noqa: ANN401
        page = await world.list(about=poster.id, **options)
        return [event.field.label for event in page.events]

    assert await labels() == ["Signed on", "Restored"]
    only = ChosenField(on=DateOn.ITEM, key="restored")
    assert await labels(field=only) == ["Restored"]


async def test_a_date_field_is_known_by_its_shape_too(world: World) -> None:
    """One made through the API may not say its kind; a computed one is not stored."""
    shapes = {
        "type": "object",
        "properties": {
            "made": {"type": "string", "pattern": PARTIAL_DATE_PATTERN},
            "worked_out": {"x-menagerist": {"kind": "computed", "result": "date"}},
        },
    }
    await world.repos.node_types.add(
        NodeType.create(
            owner_id=ME.id, slug="mug", label="Mug", attributes_schema=shapes
        )
    )
    await world.item("Mug", "mug", made="1999", worked_out="2000")
    assert _dates(await world.list()) == ["1999"]


async def test_an_event_names_its_items_with_their_covers(world: World) -> None:
    """Both ends of a connection, on the page they are on."""
    poster, person = await world.item("Poster"), await world.item("Ridley")
    edge = await world.signed(poster, person, "2001")

    page = await world.list(about=poster.id, covers=True)

    [event] = page.events
    assert (event.holder_id, event.source_id, event.target_id) == (
        edge.id,
        poster.id,
        person.id,
    )
    assert {n.name for n in page.items.nodes.values()} == {"Poster", "Ridley"}
    assert page.items.covers[person.id] == f"/thumb/{person.id}"


@pytest.mark.parametrize("newest_first", [False, True])
async def test_pages_follow_one_another(world: World, newest_first: bool) -> None:
    """Each picks up after the last, until there is no next."""
    for year in range(1980, 1985):
        await world.item(str(year), released=str(year), shown=[{"on": f"{year}-02-03"}])
    options = {"newest_first": newest_first}
    whole = _dates(await world.list(**options))
    assert len(whole) == 10

    seen: list[str] = []
    after: Cursor | None = None
    while True:
        page = await world.list(limit=4, after=after, **options)
        seen += _dates(page)
        if page.next is None:
            break
        after = page.next
    assert seen == whole


@pytest.mark.parametrize(
    ("sort", "values"),
    [
        (("value", "place"), ("soon", "released/:000000")),
        (("value", "place"), ("1979", "released")),
        (("value", "place"), ("1979", "released/:9999999999")),
        (("value", "place"), (1979, "released/:000000")),
        (("name", "place"), ("1979", "released/:000000")),
        (("value", "place"), ("1979", "a\x00/:000000")),
    ],
)
async def test_a_cursor_from_elsewhere_is_refused(
    world: World, sort: tuple[str, str], values: tuple[Any, Any]
) -> None:
    """Whether of another list or made up."""
    order = (SortOrder.ASC, SortOrder.ASC)
    cursor = Cursor(sort=sort, order=order, values=values, id=uuid.uuid7())
    with pytest.raises(InvalidCursorError):
        await world.list(after=cursor)
    fits = Cursor(
        sort=("value", "place"),
        order=order,
        values=("1979", "released/:000000"),
        id=uuid.uuid7(),
    )
    assert (await world.list(after=fits)).events == []
    with pytest.raises(InvalidCursorError, match="different sort"):
        await world.list(after=fits, newest_first=True)


@pytest.mark.parametrize(
    "options",
    [
        {"limit": 0},
        {"limit": 101},
        {"span": Span(start="soon")},
        {"span": Span(end="1984-13")},
        {"query": {"v": 1, "where": 3}},
    ],
)
async def test_what_makes_no_sense_is_refused(
    world: World, options: dict[str, Any]
) -> None:
    """A limit out of range, a bound that is not a date, or a broken query."""
    with pytest.raises(InvalidQueryError):
        await world.list(**options)
    with pytest.raises(InvalidQueryError):
        await world.undated(limit=0)


async def test_an_unknown_item_has_no_timeline(world: World) -> None:
    """Another person's is as unknown as one that never was."""
    theirs = Node.create(owner_id=uuid.UUID(int=2), name="theirs")
    await world.repos.nodes.add(theirs)
    for ask in (world.list, world.summary, world.undated):
        with pytest.raises(NodeNotFoundError):
            await ask(about=theirs.id)


async def test_a_summary_counts_periods_and_what_has_no_date(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second only up to a limit, and it says when there are more."""
    for name, released in (("a", "1979"), ("b", "1979-05"), ("c", "1986")):
        await world.item(name, released=released)
    plain = [await world.item(f"plain {n}") for n in range(3)]

    summary = await world.summary(scale=TimelineScale.DECADE)
    assert [(p.start, p.count) for p in summary.periods] == [("1970", 2), ("1980", 1)]
    assert (summary.undated, summary.undated_capped) == (3, False)
    monkeypatch.setattr(timeline, "UNDATED_CAP", 2)
    capped = await world.summary()
    assert (capped.undated, capped.undated_capped) == (2, True)

    first = await world.undated(limit=2)
    assert [n.id for n in first.nodes] == [n.id for n in plain[:2]]
    last = await world.undated(limit=2, after=first.next)
    assert [n.id for n in last.nodes] == [plain[2].id]
    assert last.next is None


async def test_a_condition_that_no_longer_applies_is_said(world: World) -> None:
    """In the list and in the summary."""
    gone = {"kind": "field", "type": "film", "key": "gone", "op": "=", "value": "x"}
    query = {"v": 1, "where": {"op": "and", "children": [gone]}}
    assert (await world.list(query=query)).warnings
    assert (await world.summary(query=query)).warnings
    assert (await world.undated(query=query)).warnings


async def test_a_bundle_without_a_timeline_says_so(world: World) -> None:
    """A mistake in wiring, not in what was asked."""
    world.repos.timeline = None
    with pytest.raises(RuntimeError, match="no timeline"):
        await world.list()


SIGNATURE: dict[str, Any] = {
    "type": "object",
    "properties": {
        "signed_on": _date(),
        "position": {"type": "string"},
        "notes": {"type": "string"},
    },
    "x-menagerist": {
        "highlights": {"card": [{"key": "signed_on"}, {"key": "position"}]}
    },
}


async def _signature_world(world: World) -> dict[str, Node]:
    """A poster with a signature on it, made by someone at an event."""
    await world.repos.node_types.add(
        NodeType.create(
            owner_id=ME.id,
            slug="signature",
            label="Signature",
            attributes_schema=SIGNATURE,
        )
    )
    for slug, label, reverse, directional in (
        ("on", "On", "Signatures", True),
        ("at", "At", "Hosted", True),
        ("beside", "Beside", None, False),
    ):
        await world.repos.edge_types.add(
            EdgeType.create(
                owner_id=ME.id,
                slug=slug,
                label=label,
                reverse_label=reverse,
                directional=directional,
            )
        )
    made = {
        "poster": await world.item("Poster", "film", released="1979"),
        "signature": await world.item(
            "Ridley on poster",
            "signature",
            signed_on="2018-05-19",
            position="Top left",
            notes="Private",
        ),
        "ridley": await world.item("Ridley", "person"),
        "con": await world.item("Comic Con", "event"),
        "next": await world.item("Beside it", "person"),
    }
    for source, kind, target in (
        ("signature", "on", "poster"),
        ("next", "beside", "signature"),
        ("signature", "signed-by", "ridley"),
        ("signature", "at", "con"),
        ("con", "made-up", "signature"),
    ):
        await world.repos.edges.add(
            Edge.create(
                owner_id=ME.id,
                source_id=made[source].id,
                target_id=made[target].id,
                type=kind,
            )
        )
    return made


def _said(page: TimelinePage) -> list[list[tuple[str, bool, list[str], int]]]:
    return [
        [
            (c.kind.type, c.kind.outgoing, [n.name for n in c.items], c.total)
            for c in details.connections
        ]
        for details in page.details
    ]


async def test_a_signature_says_who_and_where(world: World) -> None:
    """With every way it is connected, but not to the poster it is on."""
    made = await _signature_world(world)
    whose: dict[str, Any] = {"about": made["poster"].id, "connected": True}

    page = await world.list(**whose, connections="every")
    assert _dates(page) == ["1979", "2018-05-19"]
    # The poster's own date has none, as its connections are on its page.
    assert _said(page) == [
        [],
        [
            ("at", True, ["Comic Con"], 1),
            ("beside", True, ["Beside it"], 1),
            ("signed-by", True, ["Ridley"], 1),
            ("made-up", False, ["Comic Con"], 1),
        ],
    ]
    assert page.details[1].attributes == {"position": "Top left"}
    assert _said(await world.list(**whose)) == [[], []]


async def test_connections_are_said_in_the_order_chosen(world: World) -> None:
    """One that reads the same both ways is found whichever way it is asked for."""
    await _signature_world(world)
    chosen = (
        ConnectionKind(type="signed-by"),
        ConnectionKind(type="beside", outgoing=False),
        ConnectionKind(type="gone"),
    )

    page = await world.list(connections=chosen, span=Span(start="2000"))
    assert _said(page) == [
        [("signed-by", True, ["Ridley"], 1), ("beside", True, ["Beside it"], 1)]
    ]
    too_many = tuple(ConnectionKind(type=f"t{n}") for n in range(101))
    asks: list[dict[str, Any]] = [
        {"connections": too_many},
        {"without_connections": too_many},
    ]
    for asked in asks:
        with pytest.raises(InvalidQueryError, match="at most 100"):
            await world.list(**asked)


async def test_every_connection_but_those_left_out(world: World) -> None:
    """Whichever way one that reads the same both ways is left out."""
    await _signature_world(world)
    left_out = (
        ConnectionKind(type="at"),
        ConnectionKind(type="beside", outgoing=False),
    )

    page = await world.list(
        connections="every", without_connections=left_out, span=Span(start="2000")
    )
    assert _said(page) == [
        [
            ("on", True, ["Poster"], 1),
            ("signed-by", True, ["Ridley"], 1),
            ("made-up", False, ["Comic Con"], 1),
        ]
    ]


async def test_the_kinds_to_choose_from(world: World) -> None:
    """In the order they are shown: what it is joined to, then what is joined to it."""
    made = await _signature_world(world)
    use_case = ListTimelineConnections(world.repos, InMemoryAccessGuard())

    async def kinds(**options: Any) -> list[tuple[str, bool]]:  # noqa: ANN401
        query = ListTimelineConnectionsQuery(query={"v": 1}, **options)
        return [(k.type, k.outgoing) for k in await use_case.handle(query, ME)]

    mine = [("at", True), ("beside", True), ("signed-by", True), ("made-up", False)]
    assert await kinds(about=made["poster"].id, connected=True) == mine
    # Those of the poster too, by what each is called from there.
    assert await kinds() == [
        ("at", True),
        ("beside", True),
        ("on", True),
        ("signed-by", True),
        ("made-up", False),
        ("on", False),
    ]


async def test_a_connections_date_has_its_own_highlights(world: World) -> None:
    """Its type's, and nothing it is connected to, as it joins only two items."""
    await world.repos.edge_types.add(
        EdgeType.create(
            owner_id=ME.id,
            slug="met",
            label="Met",
            attributes_schema={
                "type": "object",
                "properties": {"on": _date(), "where": {"type": "string"}},
                "x-menagerist": {"highlights": {"connection": [{"key": "where"}]}},
            },
        )
    )
    ann, bob = await world.item("Ann", "person"), await world.item("Bob", "person")
    await world.repos.edges.add(
        Edge.create(
            owner_id=ME.id,
            source_id=ann.id,
            target_id=bob.id,
            type="met",
            attributes={"on": "2020", "where": "Bristol"},
        )
    )

    (details,) = (await world.list(connections="every")).details
    assert details.attributes == {"where": "Bristol"}
    assert details.connections == []


async def test_a_date_in_a_table_has_the_rest_of_its_row(world: World) -> None:
    """Each row is an event, with what was written beside it and not its date again."""
    schema = {**FILM, "x-menagerist": {"highlights": {"card": [_SHOWN_WHERE]}}}
    await world.repos.node_types.add(
        NodeType.create(
            owner_id=ME.id, slug="reel", label="Reel", attributes_schema=schema
        )
    )
    shown = [{"on": "1980", "where": "Leeds"}, {"on": "1981", "where": "York"}]
    await world.item("Alien", "reel", released="1979", shown=shown)

    page = await world.list()
    assert [d.attributes for d in page.details] == [
        {"shown": shown},
        {"shown": [{"where": "Leeds"}]},
        {"shown": [{"where": "York"}]},
    ]


async def test_a_connection_type_that_cannot_be_kept_is_refused(world: World) -> None:
    """Postgres would not take it."""
    for asked in ("connections", "without_connections"):
        bad: dict[str, Any] = {asked: (ConnectionKind(type="a\0"),)}
        with pytest.raises(InvalidQueryError):
            await world.list(**bad)


async def test_a_row_taken_out_meanwhile_leaves_its_table_out(world: World) -> None:
    """Its date was read, but the row is no longer there when the values are."""
    schema = {**FILM, "x-menagerist": {"highlights": {"card": [_SHOWN_WHERE]}}}
    await world.repos.node_types.add(
        NodeType.create(
            owner_id=ME.id, slug="reel", label="Reel", attributes_schema=schema
        )
    )
    film = await world.item("Alien", "reel", shown=[{"on": "1980", "where": "Leeds"}])
    real = world.repos.nodes.list

    async def emptied(**options: Any) -> list[Node]:  # noqa: ANN401
        nodes = await real(**options)
        return [
            replace(node, attributes={"shown": []}) if node.id == film.id else node
            for node in nodes
        ]

    world.repos.nodes.list = emptied  # type: ignore[method-assign]
    (details,) = (await world.list()).details
    assert details.attributes == {}


BY_SIGNER: dict[str, Any] = {
    "by": "related",
    "relationship": "signed-by",
    "direction": "out",
}


async def _signers(world: World) -> list[Node]:
    """Alien, signed by three; Heat, by no one."""
    alien = await world.item("Alien", released="1979")
    await world.item("Heat", released="1995")
    people = [await world.item(name, "person") for name in ("Ann", "Bo", "Cy")]
    for year, person in zip(("2001", "2002", "2003"), people, strict=True):
        await world.signed(alien, person, year)
    await world.signed(alien, people[0], "2004")
    return people


async def test_lanes_come_busiest_first_and_the_keyless_last(world: World) -> None:
    """Ties by name; a limit leaves the keyless lane and says how many more."""
    ann, bo, cy = await _signers(world)

    found = await world.lanes(lanes=BY_SIGNER)
    assert [(c.lane.label, c.count) for c in found.lanes] == [
        ("Ann", 3),
        ("Bo", 2),
        ("Cy", 2),
        (None, 1),
    ]
    assert found.more == 0
    assert found.lanes[0].lane.key == str(ann.id)
    limited = await world.lanes(lanes=BY_SIGNER, limit=2)
    assert [c.lane.key for c in limited.lanes] == [str(ann.id), str(bo.id), None]
    assert limited.more == 1
    assert cy.name == "Cy"


async def test_events_say_their_lanes_and_can_be_kept_to_some(world: World) -> None:
    """In a page and in a summary's periods; not in the items with no date."""
    ann, _, _ = await _signers(world)
    await world.item("Blank")
    keep = LaneFilter(keys=frozenset({str(ann.id)}))

    page = await world.list(lanes=BY_SIGNER, keep=keep)
    assert _dates(page) == ["1979", "2001", "2004"]
    assert [lane.label for lane in page.events[1].lanes] == ["Ann"]
    summary = await world.summary(
        lanes=BY_SIGNER, keep=keep, scale=TimelineScale.DECADE
    )
    assert [(p.start, p.count) for p in summary.periods] == [("1970", 1), ("2000", 2)]
    assert summary.undated == 1


async def test_lanes_of_a_relationship_gone_are_warned_of(world: World) -> None:
    """The events are then in no lanes, and there are none to list."""
    await _signers(world)
    gone = {**BY_SIGNER, "relationship": "made-by"}

    page = await world.list(lanes=gone, keep=LaneFilter(keys=frozenset({None})))
    assert len(page.events) == 6
    assert page.events[0].lanes == ()
    assert [w.path for w in page.warnings] == ["lanes"]
    found = await world.lanes(lanes=gone)
    assert (found.lanes, found.more, [w.path for w in found.warnings]) == (
        [],
        0,
        ["lanes"],
    )


@pytest.mark.parametrize(
    ("lanes", "message"),
    [
        ({"by": "connection"}, "Lanes are of items"),
        ({"by": "field", "type": "film", "key": "released"}, "partialdate field"),
        ({"by": "nothing"}, "`by` is one of"),
    ],
)
async def test_lanes_that_cannot_be_are_refused(
    world: World, lanes: dict[str, Any], message: str
) -> None:
    """At `lanes`."""
    with pytest.raises(InvalidQueryError, match=message) as raised:
        await world.list(lanes=lanes)
    assert raised.value.path == "lanes"


async def test_listing_lanes_needs_them_and_a_limit_in_range(world: World) -> None:
    """From 1 to the most there may be."""
    with pytest.raises(InvalidQueryError, match="Say what the lanes are"):
        await world.lanes()
    for limit in (0, timeline.MAX_LANES + 1):
        with pytest.raises(InvalidQueryError, match="The limit"):
            await world.lanes(lanes=BY_SIGNER, limit=limit)


async def test_bands_are_counted_whatever_the_lanes_keep(world: World) -> None:
    """Each band by month, in the order asked; `keep` is for a page, not for bands."""
    ann, bo, _ = await _signers(world)
    bands = [
        LaneFilter(keys=frozenset({str(ann.id)})),
        LaneFilter(beyond=frozenset({str(ann.id)})),
    ]

    found = await world.bands(
        lanes=BY_SIGNER, keep=LaneFilter(keys=frozenset({str(bo.id)})), bands=bands
    )

    assert [[(p.start, p.count) for p in band] for band in found.bands] == [
        [("1979", 1), ("2001", 1), ("2004", 1)],
        [("1979", 1), ("2002", 1), ("2003", 1)],
    ]
    assert found.warnings == []


async def test_bands_of_lanes_gone_are_empty_and_warned_of(world: World) -> None:
    """One empty band for each asked."""
    await _signers(world)
    gone = {**BY_SIGNER, "relationship": "made-by"}
    every = LaneFilter(beyond=frozenset())

    found = await world.bands(lanes=gone, bands=[every, every])

    assert (found.bands, [w.path for w in found.warnings]) == ([[], []], ["lanes"])


async def test_bands_need_lanes_and_a_few_bands(world: World) -> None:
    """At least one, and no more than there can be."""
    every = LaneFilter(beyond=frozenset())
    with pytest.raises(InvalidQueryError, match="Say what the lanes are"):
        await world.bands(bands=[every])
    for count in (0, timeline.MAX_BANDS + 1):
        with pytest.raises(InvalidQueryError, match="bands") as raised:
            await world.bands(lanes=BY_SIGNER, bands=[every] * count)
        assert raised.value.path == "bands"


def test_the_values_a_type_highlights() -> None:
    """A progress field's figures, and none removed, deleted or worked out."""
    progress = {"kind": "progress", "done": "read", "total": "pages"}
    schema: dict[str, Any] = {
        "properties": {
            "plain": {},
            "progress": {"x-menagerist": progress},
            "read": {},
            "pages": {"x-menagerist": {"kind": "computed"}},
            "old": {"x-menagerist": {"archived": True}},
            "secret": {},
        },
        "x-menagerist": {
            "highlights": {
                "card": [
                    *({"key": k} for k in ("plain", "progress", "old", "deleted")),
                    "secret",
                    {},
                ]
            }
        },
    }
    attributes = dict.fromkeys(
        ("plain", "read", "pages", "old", "deleted", "secret"), "x"
    )

    shown = highlighted_values(schema, "card", attributes)
    assert shown == {"plain": "x", "read": "x"}
    assert highlighted_values(schema, "connection", attributes) == {}
