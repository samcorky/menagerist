"""Both adapters read the same dates, in the same order, from items and connections."""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.aggregate import GroupBy, MeasureSource, ResolvedGroup
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import RelationshipInfo, ResolvedQuery, parse_query
from app.modules.graph.domain.timeline import (
    ConnectionKind,
    DatedValue,
    DateField,
    DateOn,
    JoinedItems,
    Lane,
    LaneCount,
    LaneFilter,
    Span,
    TimelineScale,
)
from app.modules.graph.ports.timeline_repository import TimelineOf
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.timeline_repository import TimelineRepository
    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER, OTHER = uuid.UUID(int=412), uuid.UUID(int=413)
SCOPE = ContentFilter(user_id=OWNER)
RELEASED = DateField(on=DateOn.ITEM, type="film", key="released")
SHOWN = DateField(on=DateOn.ITEM, type="film", key="shown", sub_key="on")
SIGNED = DateField(on=DateOn.CONNECTION, type="signed-by", key="signed_on")
FIELDS = (RELEASED, SHOWN, SIGNED)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repos(request: pytest.FixtureRequest) -> GraphRepos:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        return build_in_memory_graph_repos()
    return build_graph_repos(request.getfixturevalue("db_session"))


def _timeline(repos: GraphRepos) -> TimelineRepository:
    assert repos.timeline is not None
    return repos.timeline


def _of(text: str | None = None, **options: Any) -> TimelineOf:  # noqa: ANN401
    raw: dict[str, Any] = {"v": 1}
    if text:
        raw["where"] = {"op": "and", "children": [{"kind": "text", "q": text}]}
    resolved = ResolvedQuery(
        query=parse_query(raw),
        field_kinds={},
        search_exclusions={},
        today=date(2026, 12, 26),
    )
    return TimelineOf(**{"fields": FIELDS, "resolved": resolved, **options})


async def _item(
    repos: GraphRepos,
    name: str,
    kind: str = "film",
    owner: uuid.UUID = OWNER,
    **attributes: object,
) -> Node:
    node = Node.create(owner_id=owner, name=name, type=kind, attributes=attributes)
    await repos.nodes.add(node)
    return node


async def _signed(
    repos: GraphRepos,
    item: Node,
    person: Node,
    when: object = None,
    **more: Any,  # noqa: ANN401
) -> Edge:
    edge = Edge.create(
        **{
            "owner_id": OWNER,
            "source_id": item.id,
            "target_id": person.id,
            "type": "signed-by",
            "attributes": {} if when is None else {"signed_on": when},
            **more,
        }
    )
    await repos.edges.add(edge)
    return edge


async def _events(
    repos: GraphRepos,
    of: TimelineOf | None = None,
    **options: Any,  # noqa: ANN401
) -> list[DatedValue]:
    settings = {"span": Span(), "limit": 50, **options}
    return await _timeline(repos).events(of or _of(), scope=SCOPE, **settings)


def _values(events: list[DatedValue]) -> list[str]:
    return [event.value for event in events]


async def test_a_poster_gains_its_signatures_over_time(repos: GraphRepos) -> None:
    """Each signature is an event with both its ends, in the order they were made."""
    poster = await _item(repos, "Alien poster", "poster")
    ridley, sigourney = [
        await _item(repos, name, "person") for name in ("Ridley", "Sigourney")
    ]
    later = await _signed(repos, poster, sigourney, "2023-05-01")
    first = await _signed(repos, poster, ridley, "2019-10-12")
    await _signed(repos, poster, await _item(repos, "Undated", "person"))
    await _signed(repos, await _item(repos, "Another", "poster"), ridley, "2020")

    about = _of(about=poster.id)
    events = await _events(repos, about)

    assert [(e.value, e.holder_id, e.source_id, e.target_id) for e in events] == [
        ("2019-10-12", first.id, poster.id, ridley.id),
        ("2023-05-01", later.id, poster.id, sigourney.id),
    ]
    assert {e.field for e in events} == {SIGNED}
    # The same from the other end: what one person has signed.
    signed = await _events(repos, _of(about=ridley.id))
    assert _values(signed) == ["2019-10-12", "2020"]
    assert await _timeline(repos).undated(about, scope=SCOPE, limit=5) == []


async def test_one_items_timeline_can_have_the_dates_of_what_it_joins(
    repos: GraphRepos,
) -> None:
    """Only when asked for, and only of the connected items the search keeps."""
    poster = await _item(repos, "Poster", "poster")
    alien = await _item(repos, "Alien", released="1979-05-25")
    blade = await _item(repos, "Blade Runner", released="1982")
    for film in (alien, blade):
        await _signed(repos, poster, film)
    own = await _item(repos, "Own", released="1999")
    await _signed(repos, own, alien, "2001")

    assert await _events(repos, _of(about=poster.id)) == []
    joined = await _events(repos, _of(about=poster.id, connected=True))
    assert _values(joined) == ["1979-05-25", "1982"]
    some = await _events(repos, _of("blade", about=poster.id, connected=True))
    assert _values(some) == ["1982"]
    assert _values(await _events(repos, _of(about=own.id))) == ["1999", "2001"]


async def test_a_connections_own_date_stands_for_the_item_it_joins(
    repos: GraphRepos,
) -> None:
    """A signing has a date; a connection without one is placed by what it joins."""
    ridley = await _item(repos, "Ridley", "person")
    poster = await _item(repos, "Alien poster", released="1979")
    gig = await _item(repos, "Q and A", released="2015-06-12")
    await _signed(repos, poster, ridley, "2019-10-12")
    await _signed(repos, gig, ridley)
    of = _of(about=ridley.id, connected=True)

    assert _values(await _events(repos, of)) == ["2015-06-12", "2019-10-12"]
    # The first is through the connection that has no date, which says how it is read.
    first, second = await _events(repos, of)
    assert (first.through, first.source_id, first.target_id) == (
        "signed-by",
        gig.id,
        ridley.id,
    )
    assert second.through is None
    designed = await _signed(repos, ridley, poster, type="designed")
    joined = (await _events(repos, of))[0]
    assert (joined.value, joined.through) == ("1979", "designed")
    assert joined.source_id == designed.source_id
    # Joined twice without a date it is still there once.
    await _signed(repos, poster, ridley, type="owned-by")
    assert _values(await _events(repos, of)) == ["1979", "2015-06-12", "2019-10-12"]
    assert (await _events(repos, of))[0].through == "designed"
    # What says when it was signed is not a date, so the connection has none.
    await _signed(repos, poster, ridley, "some day")
    assert _values(await _events(repos, of)) == ["1979", "2015-06-12", "2019-10-12"]
    # With no date looked for on connections, none of them has one.
    items_only = _of(about=ridley.id, connected=True, fields=(RELEASED,))
    assert _values(await _events(repos, items_only)) == ["1979", "2015-06-12"]


async def test_dates_of_every_exactness_are_in_order(repos: GraphRepos) -> None:
    """A year on its own comes before its months, and the other way round reversed."""
    dates = ["1979-05-25", "1979", "1980", "1979-05", "1978-12-31"]
    for value in dates:
        await _item(repos, value, released=value)

    assert _values(await _events(repos)) == sorted(dates)
    newest = await _events(repos, newest_first=True)
    assert _values(newest) == sorted(dates, reverse=True)


async def test_a_page_follows_the_last_one(repos: GraphRepos) -> None:
    """In both directions, with several dates alike and several in one item."""
    for name in ("a", "b"):
        await _item(
            repos,
            name,
            released="1979",
            shown=[{"on": "1979"}, {"on": "1985-02"}, {"on": "1979"}],
        )
    for newest_first in (False, True):
        whole = await _events(repos, newest_first=newest_first)
        assert len(whole) == 8
        assert len({(e.holder_id, e.place) for e in whole}) == 8
        paged: list[DatedValue] = []
        while page := await _events(
            repos,
            newest_first=newest_first,
            limit=3,
            after=paged[-1] if paged else None,
        ):
            paged += page
        assert paged == whole


async def test_only_what_is_a_date_counts(repos: GraphRepos) -> None:
    """Whatever a field holds since its type was changed, it does not fail the read."""
    await _item(
        repos,
        "odd",
        released="soon",
        shown=[{"on": "1985-13"}, {"on": 1985}, "1985", {}, {"on": "1986"}],
    )
    await _item(repos, "wrong shape", released=["1979"], shown="1979")
    await _item(repos, "another type", "book", released="1950")

    assert [(e.value, e.position) for e in await _events(repos)] == [("1986", 5)]


async def test_a_span_takes_in_both_its_ends(repos: GraphRepos) -> None:
    """To the end of a year or month that is given as one."""
    for value in ("1978-12-31", "1979", "1979-06", "1980-12-31", "1981"):
        await _item(repos, value, released=value)

    async def within(start: str | None, end: str | None) -> list[str]:
        return _values(await _events(repos, span=Span(start=start, end=end)))

    assert await within("1979", "1980") == ["1979", "1979-06", "1980-12-31"]
    assert await within(None, "1979-06") == ["1978-12-31", "1979", "1979-06"]
    assert await within("1980-12-31", None) == ["1980-12-31", "1981"]
    # Between days, a year or a month counts as its first one.
    assert await within("1979-01-01", "1979-12-31") == ["1979", "1979-06"]
    assert await within("1979-01-02", "1979-12-31") == ["1979-06"]


async def test_a_search_keeps_its_items_and_their_connections(
    repos: GraphRepos,
) -> None:
    """A connection with a matching item at either end is one of them, once."""
    alien = await _item(repos, "Alien", released="1979")
    aliens = await _item(repos, "Aliens", released="1986")
    brazil = await _item(repos, "Brazil", released="1985")
    await _signed(repos, alien, aliens, "2001")
    await _signed(repos, brazil, alien, "2002")
    await _signed(repos, brazil, await _item(repos, "Other"), "2003")

    assert _values(await _events(repos, _of("alien"))) == [
        "1979",
        "1986",
        "2001",
        "2002",
    ]
    only = _of("alien", fields=(SIGNED,))
    assert _values(await _events(repos, only)) == ["2001", "2002"]
    assert await _events(repos, _of(fields=())) == []


async def test_a_search_with_a_typo_finds_as_much_as_elsewhere(
    repos: GraphRepos,
) -> None:
    """How close a name has to be is a setting, which each search has to make."""
    await _item(repos, "Sigourney Weaver", released="1979")
    assert _values(await _events(repos, _of("sigorney"))) == ["1979"]


async def test_an_items_own_date_fields_count(repos: GraphRepos) -> None:
    """Those it has beyond its type's, whatever its type, unless another is chosen."""

    def fields(**kinds: Any) -> dict[str, Any]:  # noqa: ANN401
        return {
            "type": "object",
            "properties": {
                key: {"type": "string", "x-menagerist": meta}
                for key, meta in kinds.items()
            },
        }

    restored = {"kind": "partialdate"}
    for name, kind, extra, attributes in (
        ("typed", "film", fields(restored=restored), {"restored": "2020-05"}),
        ("untyped", None, fields(restored={"kind": "date"}), {"restored": "2021"}),
        ("both", "film", fields(released=restored), {"released": "1979"}),
        ("text", "film", fields(note={"kind": "text"}), {"note": "1950"}),
        (
            "removed",
            "film",
            fields(gone={"kind": "date", "archived": True}),
            {"gone": "1951"},
        ),
        ("odd", "film", {"properties": []}, {"restored": "1952"}),
    ):
        node = Node.create(
            owner_id=OWNER,
            name=name,
            type=kind,
            attributes=attributes,
            extra_schema=extra,
        )
        await repos.nodes.add(node)

    events = await _events(repos)
    assert [(e.value, e.field.type, e.field.key) for e in events] == [
        ("1979", "film", "released"),
        ("2020-05", "film", "restored"),
        ("2021", "", "restored"),
    ]
    only = _of(fields=(), extra_keys=frozenset({"restored"}))
    assert _values(await _events(repos, only)) == ["2020-05", "2021"]
    assert await _events(repos, _of(fields=(), extra_keys=frozenset())) == []
    assert (
        await _timeline(repos).counts(
            _of(fields=(), extra_keys=frozenset()),
            scope=SCOPE,
            scale=TimelineScale.YEAR,
        )
        == []
    )
    none = _of(fields=(), extra_keys=frozenset())
    assert len(await _timeline(repos).undated(none, scope=SCOPE, limit=9)) == 6


async def test_deleted_and_foreign_things_have_no_dates(repos: GraphRepos) -> None:
    """Nor has a connection whose other end has gone."""
    kept = await _item(repos, "kept")
    gone = await _item(repos, "gone", released="1979")
    theirs = await _item(repos, "theirs", owner=OTHER, released="1980")
    await _signed(repos, kept, gone, "2001")
    await _signed(repos, kept, theirs, "2002")
    also = await _item(repos, "also kept")
    await _signed(repos, kept, also, "2003", owner_id=OTHER)
    cut = await _signed(repos, kept, also, "2004")
    cut.soft_delete()
    await repos.edges.save(cut)
    gone.soft_delete()
    await repos.nodes.save(gone)

    assert await _events(repos) == []
    assert await _events(repos, _of(about=kept.id, connected=True)) == []


async def test_dates_are_counted_by_period(repos: GraphRepos) -> None:
    """By month, a year on its own is counted as itself."""
    person, poster = await _item(repos, "a", "person"), await _item(repos, "b")
    for value in ("1979", "1979-05-25", "1979-05", "1986-07-18"):
        await _item(repos, value, released=value)
    await _signed(repos, poster, person, "1981")

    async def counted(scale: TimelineScale) -> dict[str, int]:
        found = await _timeline(repos).counts(_of(), scope=SCOPE, scale=scale)
        assert [p.start for p in found] == sorted(p.start for p in found)
        return {p.start: p.count for p in found}

    assert await counted(TimelineScale.DECADE) == {"1970": 3, "1980": 2}
    assert await counted(TimelineScale.YEAR) == {"1979": 3, "1981": 1, "1986": 1}
    assert await counted(TimelineScale.MONTH) == {
        "1979": 1,
        "1979-05": 2,
        "1981": 1,
        "1986-07": 1,
    }


async def test_what_has_no_date_is_listed_apart(repos: GraphRepos) -> None:
    """An item has one if any of its connections does."""
    plain = [await _item(repos, f"plain {n}") for n in range(3)]
    await _item(repos, "dated", released="1979")
    poster, person = await _item(repos, "poster"), await _item(repos, "person")
    await _signed(repos, poster, person, "2001")

    async def undated(of: TimelineOf, **options: Any) -> list[uuid.UUID]:  # noqa: ANN401
        settings = {"limit": 10, **options}
        return await _timeline(repos).undated(of, scope=SCOPE, **settings)

    assert await undated(_of()) == [n.id for n in plain]
    assert await undated(_of(), limit=2) == [n.id for n in plain[:2]]
    assert await undated(_of(), after=plain[0].id) == [n.id for n in plain[1:]]
    assert await undated(_of("plain")) == [n.id for n in plain]
    without = await undated(_of(fields=(RELEASED,)))
    assert set(without) == {n.id for n in (*plain, poster, person)}


async def _joined(
    repos: GraphRepos,
    *items: Node,
    each: int = 3,
    **options: Any,  # noqa: ANN401
) -> dict[tuple[uuid.UUID, str, bool], tuple[tuple[uuid.UUID, ...], int]]:
    found: list[JoinedItems] = await _timeline(repos).joined(
        [i.id for i in items], scope=SCOPE, each=each, **options
    )
    return {
        (f.item_id, f.kind.type, f.kind.outgoing): (f.joined, f.total) for f in found
    }


async def test_what_each_item_is_joined_to(repos: GraphRepos) -> None:
    """In each way, from either end, the first few and how many there are."""
    signature = await _item(repos, "Signature", "signature")
    other = await _item(repos, "Another", "signature")
    poster, event = await _item(repos, "Poster"), await _item(repos, "Con", "event")
    people = [await _item(repos, f"Person {n}", "person") for n in range(4)]
    for person in reversed(people):
        await _signed(repos, signature, person)
    await _signed(repos, poster, signature, type="has")
    await _signed(repos, other, event, type="at")
    await _signed(repos, signature, event, type="at")
    # The same again counts once.
    await _signed(repos, signature, people[3])

    found = await _joined(repos, signature, other)
    assert found == {
        (signature.id, "signed-by", True): (
            (people[3].id, people[2].id, people[1].id),
            4,
        ),
        (signature.id, "has", False): ((poster.id,), 1),
        (signature.id, "at", True): ((event.id,), 1),
        (other.id, "at", True): ((event.id,), 1),
    }
    at = ConnectionKind(type="at")
    assert set(await _joined(repos, signature, other, kinds=[at])) == {
        (signature.id, "at", True),
        (other.id, "at", True),
    }
    has = ConnectionKind(type="has")
    assert await _joined(repos, signature, kinds=[has]) == {}
    assert await _joined(repos, signature, kinds=[]) == {}
    # Not the item a timeline is about, which goes without saying.
    without = await _joined(repos, signature, without=poster.id)
    assert (signature.id, "has", False) not in without
    assert await _joined(repos) == {}


async def test_a_connection_that_reads_the_same_both_ways(repos: GraphRepos) -> None:
    """Is one kind whichever end it was made from."""
    ann, bob, cat = [await _item(repos, name, "person") for name in ("A", "B", "C")]
    await _signed(repos, ann, bob, type="married-to")
    await _signed(repos, cat, ann, type="married-to")
    await _signed(repos, bob, ann, type="married-to")

    found = await _joined(repos, ann, undirected=["married-to"])
    assert found == {(ann.id, "married-to", True): ((bob.id, cat.id), 2)}


async def test_only_what_is_there_is_joined(repos: GraphRepos) -> None:
    """Neither a deleted item or connection nor someone else's."""
    signature = await _item(repos, "Signature", "signature")
    gone = await _item(repos, "Gone", "person")
    await _signed(repos, signature, gone)
    gone.soft_delete()
    await repos.nodes.save(gone)
    kept = await _item(repos, "Kept", "person")
    undone = await _signed(repos, signature, kept)
    undone.soft_delete()
    await repos.edges.save(undone)
    theirs = await _item(repos, "Theirs", "person", owner=OTHER)
    await _signed(repos, signature, theirs, owner_id=OTHER)

    assert await _joined(repos, signature) == {}


async def test_the_kinds_of_connection_dated_items_have(repos: GraphRepos) -> None:
    """Of items with a date only, and with one item, only those it is joined to."""
    poster = await _item(repos, "Poster", "poster")
    film = await _item(repos, "Alien", released="1979")
    undated = await _item(repos, "Undated")
    ridley = await _item(repos, "Ridley", "person")
    await _signed(repos, poster, film, type="shows")
    await _signed(repos, film, ridley, type="directed-by")
    await _signed(repos, undated, ridley, type="written-by")

    async def kinds(
        of: TimelineOf, undirected: tuple[str, ...] = ()
    ) -> set[tuple[str, bool]]:
        found = await _timeline(repos).kinds(of, scope=SCOPE, undirected=undirected)
        assert len(found) == len(set(found))
        return {(kind.type, kind.outgoing) for kind in found}

    assert await kinds(_of()) == {("shows", False), ("directed-by", True)}
    assert await kinds(_of(), ("shows",)) == {("shows", True), ("directed-by", True)}
    # An item's own page has what it is connected to already.
    about = _of(about=poster.id, connected=True)
    assert await kinds(about) == {("directed-by", True)}
    assert await kinds(_of(about=film.id)) == set()
    assert await kinds(_of(fields=(), extra_keys=frozenset())) == set()


async def test_connections_are_read_by_their_ids(repos: GraphRepos) -> None:
    """Those that are there."""
    poster, ridley = await _item(repos, "Poster"), await _item(repos, "R", "person")
    first, second = [await _signed(repos, poster, ridley) for _ in range(2)]
    second.soft_delete()
    await repos.edges.save(second)

    found = await repos.edges.with_ids([first.id, second.id, uuid.uuid7()], scope=SCOPE)
    assert [edge.id for edge in found] == [first.id]


BY_SIGNER = ResolvedGroup(
    group=GroupBy(by="related", relationship="signed-by", direction="out"),
    kind=None,
    sources=(),
    related=RelationshipInfo(slug="signed-by", directional=True),
)


async def _signed_films(repos: GraphRepos) -> tuple[Node, Node]:
    """Alien, signed by Ridley and Sigourney apart; Heat, signed by no one."""
    alien = await _item(repos, "Alien", released="1979", format="VHS")
    await _item(repos, "Heat", released="1995")
    ridley, sigourney = [
        await _item(repos, name, "person") for name in ("Ridley", "Sigourney")
    ]
    await _signed(repos, alien, ridley, "2001")
    await _signed(repos, alien, sigourney, "2023")
    return ridley, sigourney


def _laned(events: list[DatedValue]) -> list[tuple[str, list[str | None]]]:
    return [
        (event.value, [lane.label or lane.key for lane in event.lanes])
        for event in events
    ]


async def test_a_signature_is_under_who_signed_and_the_item_under_all(
    repos: GraphRepos,
) -> None:
    """An item's own date is in each signer's lane; one with none in the keyless."""
    ridley, _ = await _signed_films(repos)

    found = await _events(repos, _of(lanes=BY_SIGNER))

    assert _laned(found) == [
        ("1979", ["Ridley", "Sigourney"]),
        ("1995", [None]),
        ("2001", ["Ridley"]),
        ("2023", ["Sigourney"]),
    ]
    assert found[2].lanes == (Lane(key=str(ridley.id), label="Ridley"),)


async def test_lanes_of_a_field_or_type_are_of_both_ends(repos: GraphRepos) -> None:
    """A connection's date is in the lanes of the items at both its ends."""
    await _signed_films(repos)
    by_type = ResolvedGroup(group=GroupBy(by="type"), kind=None, sources=())
    by_format = ResolvedGroup(
        group=GroupBy(by="field", type="film", key="format"),
        kind="choice",
        sources=(MeasureSource(types=("film",), key="format"),),
    )

    assert _laned(await _events(repos, _of(lanes=by_type))) == [
        ("1979", ["film"]),
        ("1995", ["film"]),
        ("2001", ["film", "person"]),
        ("2023", ["film", "person"]),
    ]
    assert _laned(await _events(repos, _of(lanes=by_format))) == [
        ("1979", ["VHS"]),
        ("1995", [None]),
        ("2001", ["VHS"]),
        ("2023", ["VHS"]),
    ]


async def test_some_lanes_events_can_be_kept(repos: GraphRepos) -> None:
    """By key, the keyless lane, or what the lanes shown leave over."""
    ridley, sigourney = await _signed_films(repos)

    async def kept(**keep: Any) -> list[str]:  # noqa: ANN401
        of = _of(lanes=BY_SIGNER, keep=LaneFilter(**keep))
        return _values(await _events(repos, of))

    assert await kept(keys=frozenset({str(ridley.id)})) == ["1979", "2001"]
    assert await kept(keys=frozenset({None})) == ["1995"]
    assert await kept(beyond=frozenset({str(ridley.id)})) == ["1979", "2023"]
    assert await kept(keys=frozenset({None}), beyond=frozenset()) == [
        "1979",
        "1995",
        "2001",
        "2023",
    ]
    assert await kept() == []
    newest = await _events(
        repos,
        _of(lanes=BY_SIGNER, keep=LaneFilter(keys=frozenset({str(sigourney.id)}))),
        newest_first=True,
        limit=1,
    )
    assert _values(newest) == ["2023"]
    after = await _events(
        repos,
        _of(lanes=BY_SIGNER, keep=LaneFilter(keys=frozenset({str(sigourney.id)}))),
        newest_first=True,
        after=newest[0],
    )
    assert _values(after) == ["1979"]


async def test_a_page_of_lanes_follows_the_last_one(repos: GraphRepos) -> None:
    """Every lane's events, a page at a time, each with its lanes."""
    await _signed_films(repos)
    first = await _events(repos, _of(lanes=BY_SIGNER), limit=2)
    rest = await _events(repos, _of(lanes=BY_SIGNER), after=first[-1])

    assert _laned(rest) == [("2001", ["Ridley"]), ("2023", ["Sigourney"])]


async def test_kept_lanes_are_counted_by_period(repos: GraphRepos) -> None:
    """Only what the lanes kept hold."""
    ridley, _ = await _signed_films(repos)
    of = _of(lanes=BY_SIGNER, keep=LaneFilter(keys=frozenset({str(ridley.id)})))

    found = await _timeline(repos).counts(of, scope=SCOPE, scale=TimelineScale.DECADE)

    assert {p.start: p.count for p in found} == {"1970": 1, "2000": 1}


async def test_each_lane_says_how_many_events_and_when(repos: GraphRepos) -> None:
    """Whatever is kept; an event in two lanes counts in both."""
    ridley, sigourney = await _signed_films(repos)
    of = _of(lanes=BY_SIGNER, keep=LaneFilter(keys=frozenset({None})))

    found = await _timeline(repos).lanes(of, scope=SCOPE)

    assert sorted(found, key=lambda c: c.lane.key or "~") == sorted(
        [
            LaneCount(
                lane=Lane(key=str(ridley.id), label="Ridley"),
                count=2,
                first="1979",
                last="2001",
            ),
            LaneCount(
                lane=Lane(key=str(sigourney.id), label="Sigourney"),
                count=2,
                first="1979",
                last="2023",
            ),
            LaneCount(lane=Lane(key=None), count=1, first="1995", last="1995"),
        ],
        key=lambda c: c.lane.key or "~",
    )


async def test_bands_are_counted_by_period_at_once(repos: GraphRepos) -> None:
    """Each in the order asked; an event in two lanes counted once in a band."""
    ridley, sigourney = await _signed_films(repos)
    bands = [
        LaneFilter(keys=frozenset({str(sigourney.id)})),
        LaneFilter(beyond=frozenset()),
        LaneFilter(keys=frozenset({None})),
        LaneFilter(keys=frozenset({str(ridley.id), str(sigourney.id)})),
        LaneFilter(keys=frozenset({"nobody"})),
    ]
    keep = LaneFilter(keys=frozenset({None}))

    found = await _timeline(repos).band_counts(
        _of(lanes=BY_SIGNER, keep=keep),
        scope=SCOPE,
        scale=TimelineScale.DECADE,
        bands=bands,
    )

    assert [{p.start: p.count for p in band} for band in found] == [
        {"1970": 1, "2020": 1},
        {"1970": 1, "2000": 1, "2020": 1},
        {"1990": 1},
        {"1970": 1, "2000": 1, "2020": 1},
        {},
    ]
    assert [p.start for p in found[1]] == ["1970", "2000", "2020"]


async def test_bands_need_lanes_and_some_to_count(repos: GraphRepos) -> None:
    """Without lanes, or none asked for, there is nothing in any."""
    await _signed_films(repos)
    timeline = _timeline(repos)
    every = LaneFilter(beyond=frozenset())

    assert await timeline.band_counts(
        _of(), scope=SCOPE, scale=TimelineScale.YEAR, bands=[every]
    ) == [[]]
    assert (
        await timeline.band_counts(
            _of(lanes=BY_SIGNER), scope=SCOPE, scale=TimelineScale.YEAR, bands=[]
        )
        == []
    )


async def test_without_lanes_there_are_none_to_count(repos: GraphRepos) -> None:
    """Nor any with no field to read."""
    await _signed_films(repos)

    assert await _timeline(repos).lanes(_of(), scope=SCOPE) == []
    assert await _timeline(repos).lanes(_of(fields=()), scope=SCOPE) == []


async def test_a_connection_of_another_kind_is_under_its_ends_lanes(
    repos: GraphRepos,
) -> None:
    """A screening of a signed film is under everyone who signed the film."""
    await _signed_films(repos)
    alien = next(
        n
        for n in await repos.nodes.list(scope=SCOPE, after=None, limit=10)
        if n.name == "Alien"
    )
    cinema = await _item(repos, "Watershed", "place")
    await _signed(repos, alien, cinema, "2010", type="shown-at")
    shown = DateField(on=DateOn.CONNECTION, type="shown-at", key="signed_on")
    of = _of(fields=(*FIELDS, shown), lanes=BY_SIGNER)

    found = [e for e in await _events(repos, of) if e.value == "2010"]

    assert _laned(found) == [("2010", ["Ridley", "Sigourney"])]
