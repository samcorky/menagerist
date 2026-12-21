"""The Wikidata provider, over recorded responses (no network).

Fixtures in `fixtures/wikidata/` were taken from the live API on 2026-12-04 and trimmed
to what the provider reads (Wikidata's data is CC0):

- `search_people.json`: action=query&list=search for "val kilmer
  haswbstatement:P31=Q5", the titles only
- `person.json`: wbgetentities for Q191084, with labels, description, aliases and the
  claims used
- `labels.json`: wbgetentities for the birthplace and occupations, labels only
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.enrichment.adapters.providers.wikidata_provider import WikidataProvider
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).parent / "fixtures" / "wikidata"
API = "https://www.wikidata.org/w/api.php"
KILMER = "Q191084"

# People are humans and the musical groups an artist may be.
PEOPLE = "P31=Q5|P31=Q215380|P31=Q5741069|P31=Q2088357"


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES / name).read_bytes())
    return loaded


class Wikidata(InMemoryOutboundHttp):
    """Answers the one API address by what each request asks for."""

    def __init__(self, **entities: dict[str, Any]) -> None:
        super().__init__()
        labels = _load("labels.json")["entities"]
        self.entities = {**_load("person.json")["entities"], **labels, **entities}
        self.found = [
            row["title"] for row in _load("search_people.json")["query"]["search"]
        ]

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        max_bytes: int | None = None,
        admin_configured: bool = False,
    ) -> OutboundResponse:
        """Reply by the action and ids asked for."""
        asked = dict(params or {})
        if asked.get("action") == "query":
            body: dict[str, Any] = {
                "query": {"search": [{"title": t} for t in self.found]}
            }
        elif asked.get("action") == "wbgetclaims":
            held = self.entities.get(str(asked["entity"]), {}).get("claims", {})
            prop = str(asked["property"])
            body = {"claims": {prop: held[prop]} if prop in held else {}}
        else:
            wanted = str(asked.get("ids", "")).split("|")
            body = {
                "entities": {
                    i: self.entities.get(i, {"id": i, "missing": ""}) for i in wanted
                }
            }
        self.reply(
            url, OutboundResponse(url=url, status=200, body=json.dumps(body).encode())
        )
        return await super().get(
            url, headers=headers, params=params, max_bytes=max_bytes
        )


def test_it_describes_itself_as_a_key_free_source() -> None:
    """The key names its settings group, `enrichment_wikidata`."""
    info = WikidataProvider(Wikidata()).info

    assert (info.key, info.label, info.needs_api_key) == ("wikidata", "Wikidata", False)
    assert [kind.key for kind in info.kinds] == ["movie", "tv", "book", "person"]
    assert WikidataProvider(Wikidata()).has_api_key is False
    # Commons pictures may be copied while their credit stays with the copy.
    assert info.pictures_saveable is True


async def test_a_name_searches_people_only() -> None:
    """The source filters to humans, so an episode about someone is never offered."""
    http = Wikidata()

    found = await WikidataProvider(http).search(
        "person", "Val Kilmer", limit=5, offset=2
    )

    asked = http.requests[0].params
    assert asked["srsearch"] == f"Val Kilmer haswbstatement:{PEOPLE}"
    assert (asked["srlimit"], asked["sroffset"]) == (5, 2)
    first = found[0]
    assert (first.external_id, first.title) == (KILMER, "Val Kilmer")
    assert first.details[0].startswith("American actor")
    assert first.details[1] == "born 1959, died 2025"
    assert first.url == f"https://www.wikidata.org/wiki/{KILMER}"
    assert "imdb:nm0000174" in first.identifiers
    assert f"wikidata:{KILMER}" in first.identifiers
    # A result with no record behind it is left out.
    assert [c.external_id for c in found] == [KILMER]


@pytest.mark.parametrize(
    ("typed", "statement"),
    [
        ("nm0000174", "haswbstatement:P345=nm0000174"),
        ("https://www.imdb.com/name/nm0000174/", "haswbstatement:P345=nm0000174"),
    ],
)
async def test_an_imdb_id_or_link_looks_the_person_up_by_it(
    typed: str, statement: str
) -> None:
    """A shared id finds the one record, with no guessing by name."""
    http = Wikidata()

    await WikidataProvider(http).search("person", typed)

    assert http.requests[0].params["srsearch"] == f"{statement} haswbstatement:{PEOPLE}"


async def test_a_wikidata_id_is_read_directly() -> None:
    """Pasting the id or its address needs no search."""
    http = Wikidata()

    found = await WikidataProvider(http).search(
        "person", f"https://www.wikidata.org/wiki/{KILMER}"
    )

    assert [c.external_id for c in found] == [KILMER]
    assert http.requests[0].params["action"] == "wbgetentities"


async def test_typed_search_operators_are_not_passed_on() -> None:
    """What a person types is words, not the search engine's own commands."""
    http = Wikidata()

    await WikidataProvider(http).search("person", 'haswbstatement:P31=Q11424 "x"')

    assert http.requests[0].params["srsearch"] == (
        f"haswbstatement P31 Q11424 x haswbstatement:{PEOPLE}"
    )


async def test_blank_text_and_an_empty_result_ask_for_no_records() -> None:
    """Nothing typed asks nothing; nothing found needs no second call."""
    http = Wikidata()
    http.found = []

    assert await WikidataProvider(http).search("person", "  ") == []
    assert await WikidataProvider(http).search("person", "zzz") == []
    assert len(http.requests) == 1


async def test_a_person_is_fetched_with_dates_places_and_shared_ids() -> None:
    """References are named, and dates keep the precision the source gives."""
    record = await WikidataProvider(Wikidata()).fetch("person", KILMER)

    assert record.external_id == KILMER
    assert record.fields["name"] == "Val Kilmer"
    assert record.fields["birth_date"] == "1959-12-31"
    assert record.fields["death_date"] == "2025-04-01"
    assert record.fields["birth_place"] == {"label": "Los Angeles"}
    assert record.fields["occupations"] == ["film actor", "voice actor"]
    assert record.fields["also_known_as"][0] == "Val Edward Kilmer"
    assert record.fields["imdb_id"] == "nm0000174"
    assert record.fields["tmdb_id"] == "5576"
    assert record.fields["open_library_ids"] == ["OL3643492A", "OL12265161A"]
    assert set(record.identifiers) == {
        "imdb:nm0000174",
        "olauthor:OL3643492A",
        "tmdbperson:5576",
        f"wikidata:{KILMER}",
    }


def _dated(
    precision: int, time: str = "+1959-12-31T00:00:00Z", rank: str = "normal"
) -> dict[str, Any]:
    value = {"time": time, "precision": precision}
    return {
        "rank": rank,
        "mainsnak": {"snaktype": "value", "datavalue": {"value": value}},
    }


def _person(**claims: list[dict[str, Any]]) -> dict[str, Any]:
    human = {"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}
    return {
        "id": "Q42",
        "labels": {"en": {"value": "Someone"}},
        "claims": {"P31": [human], **claims},
    }


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ([_dated(9)], "1959"),
        ([_dated(10)], "1959-12"),
        ([_dated(7)], None),
        ([_dated(11, "-0100-01-01T00:00:00Z")], None),
        ([_dated(11, rank="deprecated")], None),
        ([_dated(9), _dated(11, "+1960-01-02T00:00:00Z", "preferred")], "1960-01-02"),
        ([{"rank": "normal", "mainsnak": {"snaktype": "somevalue"}}], None),
    ],
)
async def test_a_date_is_given_as_precisely_as_the_source_knows_it(
    claims: list[dict[str, Any]], expected: str | None
) -> None:
    """No day it did not state; a preferred statement wins, a withdrawn one never."""
    http = Wikidata(Q42=_person(P569=claims))

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_date"] == expected


def _statement(value: object) -> dict[str, Any]:
    return {"rank": "normal", "mainsnak": {"datavalue": {"value": value}}}


def _town(**coordinate: object) -> dict[str, Any]:
    return {
        "id": "Q65",
        "labels": {"en": {"value": "Truro"}},
        "claims": {"P625": [_statement(coordinate)]},
    }


EARTH = "http://www.wikidata.org/entity/Q2"


async def test_a_birthplace_carries_its_point() -> None:
    """The place's own record says where it is."""
    http = Wikidata(
        Q42=_person(P19=[_statement({"id": "Q65"})]),
        Q65=_town(latitude=50.263195123, longitude=-5.051, globe=EARTH),
    )

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] == {
        "lat": 50.263195,
        "lon": -5.051,
        "label": "Truro",
    }


@pytest.mark.parametrize(
    "coordinate",
    [
        {"latitude": 1, "longitude": 1, "globe": "http://www.wikidata.org/entity/Q405"},
        {"latitude": 91, "longitude": 0, "globe": EARTH},
        {"latitude": 0, "longitude": 181, "globe": EARTH},
        {"globe": EARTH},
    ],
    ids=["on the moon", "past a pole", "past 180", "no numbers"],
)
async def test_a_birthplace_with_no_point_on_earth_is_its_name(
    coordinate: dict[str, object],
) -> None:
    """A name is still worth having."""
    http = Wikidata(
        Q42=_person(P19=[_statement({"id": "Q65"})]), Q65=_town(**coordinate)
    )

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] == {"label": "Truro"}


def _area(name: str, **claims: list[dict[str, Any]]) -> dict[str, Any]:
    return {"labels": {"en": {"value": name}}, "claims": claims}


async def test_a_birthplace_is_named_with_what_it_lies_in() -> None:
    """Town, county, state and country; a district it has left is passed over."""
    left: dict[str, Any] = _statement({"id": "Q900"}) | {"qualifiers": {"P582": [{}]}}
    town = _area(
        "Landstuhl",
        P17=[_statement({"id": "Q183"})],
        P131=[left, _statement({"id": "Q901"})],
    ) | {"id": "Q65"}
    http = Wikidata(
        Q42=_person(P19=[_statement({"id": "Q65"})]),
        Q65=town,
        Q900={"id": "Q900", **_area("Old district")},
        Q901={
            "id": "Q901",
            **_area("Kaiserslautern", P131=[_statement({"id": "Q1200"})]),
        },
        Q1200={
            "id": "Q1200",
            **_area("Rhineland-Palatinate", P131=[_statement({"id": "Q183"})]),
        },
        Q183={"id": "Q183", **_area("Germany")},
    )

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] == {
        "label": "Landstuhl, Kaiserslautern, Rhineland-Palatinate, Germany"
    }


async def test_a_birthplace_with_a_point_says_its_country() -> None:
    """The country is what totals count places by."""
    town = _area(
        "Landstuhl",
        P17=[_statement({"id": "Q183"})],
        P625=[
            _statement(
                {
                    "latitude": 49.41,
                    "longitude": 7.57,
                    "globe": "http://www.wikidata.org/entity/Q2",
                }
            )
        ],
    ) | {"id": "Q65"}
    http = Wikidata(
        Q42=_person(P19=[_statement({"id": "Q65"})]),
        Q65=town,
        Q183={"id": "Q183", **_area("Germany")},
    )

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] == {
        "lat": 49.41,
        "lon": 7.57,
        "label": "Landstuhl, Germany",
        "country": "Germany",
    }


async def test_areas_that_name_each_other_are_followed_once() -> None:
    """A loop in the source's records ends the chain."""
    http = Wikidata(
        Q42=_person(P19=[_statement({"id": "Q65"})]),
        Q65={"id": "Q65", **_area("Town", P131=[_statement({"id": "Q901"})])},
        Q901={"id": "Q901", **_area("Area", P131=[_statement({"id": "Q901"})])},
    )

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] == {"label": "Town, Area"}


async def test_a_sparse_record_leaves_fields_empty_and_asks_for_no_labels() -> None:
    """Nothing referred to means no second request."""
    http = Wikidata(Q42=_person())

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] is None
    assert record.fields["occupations"] == []
    assert record.fields["description"] is None
    assert len(http.requests) == 1


@pytest.mark.parametrize("external_id", ["Q999999", "nm0000174", "Q65"])
async def test_a_missing_record_or_one_that_is_not_a_person_is_not_found(
    external_id: str,
) -> None:
    """A bad id is never sent, and a city is not a person."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(Wikidata()).fetch("person", external_id)


async def test_a_records_page_shows_the_person() -> None:
    """The description is its summary; links to works come with films and books."""
    page = await WikidataProvider(Wikidata()).record("person", KILMER)

    assert page.record.external_id == KILMER
    assert page.summary is not None
    assert page.related == ()


async def test_it_offers_no_pictures() -> None:
    """Its pictures live elsewhere under licences of their own."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(Wikidata()).image("anything")


async def test_an_unknown_kind_is_refused() -> None:
    """Only people so far."""
    with pytest.raises(UnknownRecordKindError):
        await WikidataProvider(Wikidata()).search("film", "x")


@pytest.mark.parametrize(
    "reply",
    [
        OutboundHttpError(OutboundFailure.TIMEOUT),
        OutboundResponse(url=API, status=429, body=b""),
        OutboundResponse(url=API, status=200, body=b"not json"),
    ],
)
async def test_a_failed_or_unreadable_reply_is_the_source_being_unavailable(
    reply: OutboundHttpError | OutboundResponse,
) -> None:
    """The person is told to try again, and the failure is recorded."""
    http = InMemoryOutboundHttp()
    http.reply(API, reply)

    with pytest.raises(ProviderUnavailableError):
        await WikidataProvider(http).fetch("person", KILMER)


async def test_it_asks_wikidata_to_refuse_it_when_its_servers_lag() -> None:
    """Their advice for the action API, so a busy cluster is left alone."""
    http = Wikidata()

    await WikidataProvider(http).fetch("person", KILMER)

    assert {request.params["maxlag"] for request in http.requests} == {5}


@pytest.mark.parametrize(
    ("code", "failure"),
    [
        ("maxlag", SourceFailure.RATE_LIMITED),
        ("ratelimited", SourceFailure.RATE_LIMITED),
        ("internal_api_error_DBQueryError", SourceFailure.UNREADABLE),
    ],
)
async def test_an_error_inside_a_good_reply_is_not_a_missing_person(
    code: str, failure: SourceFailure
) -> None:
    """The API reports errors with a 200, which never means nothing is there."""
    body = json.dumps({"error": {"code": code, "info": "..."}}).encode()
    http = InMemoryOutboundHttp()
    http.reply(API, OutboundResponse(url=API, status=200, body=body))

    with pytest.raises(ProviderUnavailableError) as raised:
        await WikidataProvider(http).fetch("person", KILMER)

    assert raised.value.failure is failure


@pytest.mark.parametrize(
    ("status", "body"),
    [(429, b""), (200, b'{"error": {"code": "maxlag"}}')],
    ids=["refused", "lagging"],
)
async def test_a_refusal_carries_how_long_to_wait(status: int, body: bytes) -> None:
    """Whether the status says so or the reply does."""
    http = InMemoryOutboundHttp()
    http.reply(
        API,
        OutboundResponse(
            url=API, status=status, headers={"retry-after": "5"}, body=body
        ),
    )

    with pytest.raises(ProviderUnavailableError) as caught:
        await WikidataProvider(http).fetch("person", KILMER)

    assert caught.value.retry_after == 5


TOP_GUN, BREAKING_BAD, HOBBIT = "Q110138", "Q1079", "Q74287"


def works(*found: str) -> Wikidata:
    """Wikidata holding the recorded film, series and book; a search finds `found`."""
    http = Wikidata(
        **_load("works.json")["entities"], **_load("work_labels.json")["entities"]
    )
    http.found = list(found)
    return http


@pytest.mark.parametrize(
    ("kind", "found", "classes"),
    [
        ("movie", TOP_GUN, ["P31=Q11424", "P31=Q20650540"]),
        ("tv", BREAKING_BAD, ["P31=Q5398426", "P31=Q1259759"]),
        ("book", HOBBIT, ["P31=Q7725634", "P31=Q8261"]),
    ],
)
async def test_a_title_searches_only_records_of_the_kind(
    kind: str, found: str, classes: list[str]
) -> None:
    """Any of the kind's classes will do, and nothing else is offered."""
    http = works(found, KILMER)

    results = await WikidataProvider(http).search(kind, "a title")

    words, _, statements = str(http.requests[0].params["srsearch"]).partition(
        " haswbstatement:"
    )
    assert words == "a title"
    assert set(classes) <= set(statements.split("|"))
    assert "P31=Q5" not in statements.split("|")
    assert [c.external_id for c in results] == [found]


@pytest.mark.parametrize(
    "typed", ["tt0092099", "https://www.imdb.com/title/tt0092099/?ref_=x"]
)
async def test_an_imdb_title_id_or_link_looks_a_film_up_by_it(typed: str) -> None:
    """The shared id finds the one record."""
    http = works(TOP_GUN)

    await WikidataProvider(http).search("movie", typed)

    asked = str(http.requests[0].params["srsearch"])
    assert asked.startswith("haswbstatement:P345=tt0092099 haswbstatement:P31=")


async def test_a_film_result_says_what_it_is() -> None:
    """The description and the year tell two of the same title apart."""
    found = await WikidataProvider(works(TOP_GUN)).search("movie", "top gun")

    assert found[0].title == "Top Gun"
    assert found[0].details == ("1986 film directed by Tony Scott", "released 1986")
    assert found[0].identifiers == (
        "imdb:tt0092099",
        "tmdbmovie:744",
        f"wikidata:{TOP_GUN}",
    )


async def test_a_film_is_fetched_with_its_credits_named() -> None:
    """The earliest release date, minutes, and the shared ids."""
    record = await WikidataProvider(works()).fetch("movie", TOP_GUN)

    assert record.fields == {
        "title": "Top Gun",
        "original_title": "Top Gun",
        "description": "1986 film directed by Tony Scott",
        "release_date": "1986-05-16",
        "release_year": 1986,
        "runtime": 109,
        "genres": ["action film", "drama film"],
        "directors": ["Tony Scott"],
        "cast": ["Tom Cruise", "Kelly McGillis", "Val Kilmer"],
        "production_countries": ["United States"],
        "original_language": "English",
        "imdb_id": "tt0092099",
        "tmdb_id": "744",
        "wikidata_id": TOP_GUN,
        "url": f"https://www.wikidata.org/wiki/{TOP_GUN}",
    }
    assert record.kind == "movie"
    assert record.identifiers == (
        "imdb:tt0092099",
        "tmdbmovie:744",
        f"wikidata:{TOP_GUN}",
    )


async def test_a_series_is_fetched_with_its_run_and_makers() -> None:
    """Dates of the run, seasons and episodes, creators and network."""
    record = await WikidataProvider(works()).fetch("tv", BREAKING_BAD)

    fields = record.fields
    assert (fields["name"], fields["first_air_date"], fields["first_air_year"]) == (
        "Breaking Bad",
        "2008-01-20",
        2008,
    )
    assert fields["last_air_date"] == "2013-09-29"
    assert (fields["number_of_seasons"], fields["number_of_episodes"]) == (5, 62)
    assert fields["creators"] == ["Vince Gilligan"]
    assert fields["networks"] == ["AMC"]
    assert fields["origin_country"] == ["United States"]
    assert fields["tmdb_id"] == "1396"
    assert record.identifiers == (
        "imdb:tt0903747",
        "tmdbtv:1396",
        f"wikidata:{BREAKING_BAD}",
    )


async def test_a_book_is_fetched_as_the_work() -> None:
    """When it was first published, and the work it is at Open Library."""
    record = await WikidataProvider(works()).fetch("book", HOBBIT)

    fields = record.fields
    assert (fields["title"], fields["authors"]) == ("The Hobbit", ["J. R. R. Tolkien"])
    assert (fields["first_publish_date"], fields["first_publish_year"]) == (
        "1937-09-21",
        1937,
    )
    assert fields["original_language"] == "English"
    assert fields["open_library_work_id"] == "OL27482W"
    assert record.identifiers == ("olwork:OL27482W", f"wikidata:{HOBBIT}")


@pytest.mark.parametrize(
    ("kind", "found", "groups"),
    [
        (
            "movie",
            TOP_GUN,
            [
                ("directors", "Directed by", ["Tony Scott"]),
                ("cast", "Cast", ["Tom Cruise", "Kelly McGillis", "Val Kilmer"]),
            ],
        ),
        (
            "tv",
            BREAKING_BAD,
            [
                ("creators", "Created by", ["Vince Gilligan"]),
                ("cast", "Cast", ["Anna Gunn", "Aaron Paul", "Dean Norris"]),
            ],
        ),
        ("book", HOBBIT, [("authors", "Written by", ["J. R. R. Tolkien"])]),
    ],
)
async def test_a_works_page_links_the_people_behind_it(
    kind: str, found: str, groups: list[tuple[str, str, list[str]]]
) -> None:
    """Each is a person record here, so they can be matched and connected."""
    page = await WikidataProvider(works()).record(kind, found)

    assert [(g.key, g.label, [r.title for r in g.records]) for g in page.related] == (
        groups
    )
    assert {g.kind for g in page.related} == {"person"}
    first = page.related[0].records[0]
    assert first.identifiers == (f"wikidata:{first.external_id}",)
    assert first.url == f"https://www.wikidata.org/wiki/{first.external_id}"


async def test_a_record_of_another_kind_is_not_found() -> None:
    """A book's id is no film."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(works()).fetch("movie", HOBBIT)


async def test_many_records_are_asked_for_a_few_at_a_time() -> None:
    """Whole records are large and the service caps how many names one call takes."""
    cast = [
        {"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": f"Q{n}"}}}}
        for n in range(1000, 1100)
    ]
    film = _load("works.json")["entities"][TOP_GUN]
    film["claims"]["P161"] = cast
    film["claims"]["P57"] = cast[50:]
    film["claims"]["P136"] = [
        {"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": f"Q{n}"}}}}
        for n in range(2000, 2040)
    ]
    http = works(*(f"Q{n}" for n in range(3000, 3025)))
    http.entities[TOP_GUN] = film

    await WikidataProvider(http).fetch("movie", TOP_GUN)
    await WikidataProvider(http).search("movie", "x", limit=25)

    sizes = [
        (str(r.params["props"]), len(str(r.params["ids"]).split("|")))
        for r in http.requests
        if "ids" in r.params
    ]
    assert all(size <= (5 if "claims" in props else 50) for props, size in sizes)
    assert sum(size for props, size in sizes if props == "labels") > 50


@pytest.mark.parametrize(
    ("kind", "typed", "statement"),
    [
        ("movie", "https://www.themoviedb.org/movie/744-top-gun", "P4947=744"),
        ("movie", "tmdb:744", "P4947=744"),
        ("tv", "tv/1396", "P4983=1396"),
        ("person", "https://www.themoviedb.org/person/5576", "P4985=5576"),
        ("book", "https://openlibrary.org/works/OL27482W/The_Hobbit", "P648=OL27482W"),
        ("book", "OL27482W", "P648=OL27482W"),
        ("person", "openlibrary.org/authors/OL26320A", "P648=OL26320A"),
    ],
)
async def test_another_sources_id_or_link_looks_the_record_up_by_it(
    kind: str, typed: str, statement: str
) -> None:
    """An item matched at TMDB or Open Library needs no search by name."""
    http = works()

    await WikidataProvider(http).search(kind, typed)

    asked = str(http.requests[0].params["srsearch"])
    assert asked.startswith(f"haswbstatement:{statement} haswbstatement:P31=")


@pytest.mark.parametrize(
    ("kind", "typed"),
    [("movie", "tv/1396"), ("tv", "https://www.themoviedb.org/movie/744")],
)
async def test_another_kinds_tmdb_number_finds_nothing(kind: str, typed: str) -> None:
    """TMDB numbers each kind separately, so it is not this record."""
    http = works(TOP_GUN)

    assert await WikidataProvider(http).search(kind, typed) == []
    assert http.requests == []


@pytest.mark.parametrize(
    ("kind", "typed"), [("movie", "1917"), ("book", "tmdb:744"), ("movie", "OL27482W")]
)
async def test_text_that_names_no_id_of_the_kind_is_searched_as_words(
    kind: str, typed: str
) -> None:
    """A bare number may be a title, and a book has no TMDB number."""
    http = works()

    await WikidataProvider(http).search(kind, typed)

    assert "P4947" not in str(http.requests[0].params["srsearch"])
    assert "P648" not in str(http.requests[0].params["srsearch"])


@pytest.mark.parametrize(
    ("kind", "ids", "statements"),
    [
        ("person", ("imdb:nm0000174", "tmdbperson:5576"), "P345=nm0000174|P4985=5576"),
        ("movie", ("imdb:tt0092099", "tmdbmovie:744"), "P345=tt0092099|P4947=744"),
        ("tv", ("tmdbtv:1396",), "P4983=1396"),
        ("book", ("olwork:OL27482W",), "P648=OL27482W"),
        ("person", ("olauthor:OL26320A",), "P648=OL26320A"),
        (
            "person",
            ("viaf:109557338", "isni:0000000121707484"),
            "P214=109557338|P213=0000000121707484",
        ),
        (
            "person",
            ("mbartist:b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d", "discogsartist:82730"),
            "P434=b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d|P1953=82730",
        ),
    ],
)
async def test_shared_ids_are_looked_up_in_one_search(
    kind: str, ids: tuple[str, ...], statements: str
) -> None:
    """Any of the ids will do."""
    http = works()

    await WikidataProvider(http).find(kind, ids)

    asked = str(http.requests[0].params["srsearch"])
    assert asked.startswith(f"haswbstatement:{statements} haswbstatement:P31=")


async def test_a_wikidata_id_is_read_without_a_search() -> None:
    """It names the record outright."""
    http = works()

    found = await WikidataProvider(http).find(
        "movie", ("imdb:tt0092099", f"wikidata:{TOP_GUN}")
    )

    assert [c.external_id for c in found] == [TOP_GUN]
    assert [r.params["action"] for r in http.requests] == ["wbgetentities"]


@pytest.mark.parametrize(
    ("kind", "ids"),
    [
        ("book", ("imdb:tt0092099", "isbn:9780441172719")),
        ("movie", ("imdb:nm0000174", "tmdbtv:1396", "olauthor:OL1A")),
        ("movie", ("viaf:109557338", "discogsartist:82730")),
        ("book", ("isni:0000000121707484",)),
        ("person", ()),
    ],
)
async def test_ids_that_cannot_name_a_record_of_the_kind_ask_nothing(
    kind: str, ids: tuple[str, ...]
) -> None:
    """No request goes out for them."""
    http = works()

    assert await WikidataProvider(http).find(kind, ids) == []
    assert http.requests == []


async def test_a_records_ids_include_the_numbers_other_sources_use() -> None:
    """This is what lets Wikidata bridge them."""
    record = await WikidataProvider(works()).fetch("movie", TOP_GUN)

    assert "tmdbmovie:744" in record.identifiers


async def test_it_offers_no_large_picture_either() -> None:
    """There is no picture at this source, large or small."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(Wikidata()).large_image("anything")
