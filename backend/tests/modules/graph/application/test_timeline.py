"""Whose dates a timeline has, and from which fields."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application import timeline
from app.modules.graph.application.timeline import (
    ChosenField,
    ListTimeline,
    ListTimelineQuery,
    ListUndated,
    ListUndatedQuery,
    SummariseTimeline,
    SummariseTimelineQuery,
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
from app.modules.graph.domain.timeline import DateOn, Span, TimelineScale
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
