"""The TMDB provider, over recorded responses (no network).

Fixtures in `fixtures/tmdb/` were taken from the live API on 2026-12-01 and trimmed to
the fields the provider reads: searches for "dune" (films), "breaking bad" (TV) and
"keanu reeves" (people), and the records `/movie/603`, `/tv/1396` and `/person/6384`
with `append_to_response`. The film's and series' `external_ids` (IMDb and
Wikidata) were added from the live API on 2026-12-02.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.modules.enrichment.adapters.providers.tmdb_provider import (
    MAX_TEXT,
    TmdbProvider,
)
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import (
    ProviderImage,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)

FIXTURES = Path(__file__).parent / "fixtures" / "tmdb"
API = "https://api.themoviedb.org/3"
TOKEN = "secret-read-token"
PICTURE = "https://image.tmdb.org/t/p/w185/{ref}"


def fixture(name: str) -> dict[str, Any]:
    """A recorded response body."""
    body: dict[str, Any] = json.loads(
        (FIXTURES / f"{name}.json").read_text(encoding="utf-8")
    )
    return body


def served(
    url: str, body: bytes | dict[str, Any], status: int = 200
) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for a dict)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return OutboundResponse(url=url, status=status, body=raw)


def world(**replies: dict[str, Any]) -> InMemoryOutboundHttp:
    """TMDB answering the given paths (`search_movie` for `/search/movie`)."""
    http = InMemoryOutboundHttp()
    for name, body in replies.items():
        path = "/" + name.replace("__", "/")
        http.reply(f"{API}{path}", served(f"{API}{path}", body))
    return http


def provider(http: InMemoryOutboundHttp, token: str | None = TOKEN) -> TmdbProvider:
    """The provider over a client that serves recorded replies."""
    return TmdbProvider(http, token)


def paths(http: InMemoryOutboundHttp) -> list[str]:
    """What was asked for, without the host."""
    return [request.url.removeprefix(API) for request in http.requests]


def test_it_describes_itself_as_a_source_that_needs_a_key_and_a_credit() -> None:
    """It describes itself as a source that needs a key and a credit."""
    info = provider(InMemoryOutboundHttp()).info

    assert (info.key, info.label, info.needs_api_key) == ("tmdb", "TMDB", True)
    kinds = [kind.key for kind in info.kinds]
    assert kinds == ["movie", "tv", "season", "episode", "person", "collection"]
    assert info.kind("collection").label == "Film collections"  # type: ignore[union-attr]
    assert info.attribution is not None
    assert "not endorsed, certified, or otherwise approved by TMDB" in info.attribution
    assert info.website == "https://www.themoviedb.org"
    assert info.search_hint is not None
    assert "tmdb:" in info.search_hint


async def test_it_searches_films_and_words_each_result_as_a_film() -> None:
    """It searches films and words each result as a film."""
    http = world(search__movie=fixture("search_movie"))

    found = await provider(http).search("movie", "dune")

    assert [c.title for c in found] == ["Dune", "Dune: Part Three", "Dune: Part Two"]
    assert found[0].external_id == "438631"
    assert found[0].details[0] == "2021"
    assert found[0].details[1].startswith("Paul Atreides")
    assert found[0].image is not None
    assert found[0].image.endswith(".jpg")
    assert "/" not in found[0].image


async def test_it_sends_the_token_and_the_query_in_the_standard_way() -> None:
    """It sends the token and the query in the standard way."""
    http = world(search__movie=fixture("search_movie"))

    await provider(http).search("movie", "  dune  ")

    request = http.requests[0]
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.params["query"] == "dune"
    assert request.params["include_adult"] == "false"
    assert request.admin_configured is False


async def test_it_shows_a_series_first_aired_year_and_its_original_name() -> None:
    """It shows a series first aired year and its original name."""
    http = world(search__tv=fixture("search_tv"))

    found = await provider(http).search("tv", "breaking bad")

    assert found[0].title == "Breaking Bad"
    assert found[0].details[0] == "2008"
    assert all(len(line) <= 161 for c in found for line in c.details)


async def test_it_shows_a_person_by_department_and_best_known_work() -> None:
    """It shows a person by department and best known work."""
    http = world(search__person=fixture("search_person"))

    found = await provider(http).search("person", "keanu reeves")

    assert found[0].title == "Keanu Reeves"
    assert found[0].details[0] == "Acting"
    assert found[0].details[1].startswith("Known for ")
    assert found[0].details[1].count(",") == 2


async def test_it_cuts_a_long_overview_at_a_word_with_an_ellipsis() -> None:
    """It cuts a long overview at a word with an ellipsis."""
    long = {"results": [{"id": 1, "title": "T", "overview": "word " * 100}]}
    http = world(search__movie=long)

    found = await provider(http).search("movie", "t")

    overview = found[0].details[0]
    assert overview.endswith("word…")
    assert len(overview) <= 161


async def test_it_returns_no_more_than_the_limit() -> None:
    """It returns no more than the limit."""
    http = world(search__movie=fixture("search_movie"))

    found = await provider(http).search("movie", "dune", limit=2)

    assert len(found) == 2


def twenty() -> dict[str, Any]:
    """A full page of TMDB results, numbered 1 to 20."""
    return {"results": [{"id": n, "title": f"Film {n}"} for n in range(1, 21)]}


async def test_an_offset_reads_the_page_that_holds_it() -> None:
    """TMDB answers 20 a page, so record 21 is the first on page 2."""
    http = world(search__movie=twenty())

    found = await provider(http).search("movie", "film", limit=5, offset=20)

    assert [request.params["page"] for request in http.requests] == [2]
    assert [c.external_id for c in found] == ["1", "2", "3", "4", "5"]


async def test_a_window_across_two_pages_reads_both() -> None:
    """Records 19 to 22 are the last two of page 1 and the first two of page 2."""
    http = world(search__movie=twenty())

    found = await provider(http).search("movie", "film", limit=4, offset=18)

    assert [request.params["page"] for request in http.requests] == [1, 2]
    assert [c.external_id for c in found] == ["19", "20", "1", "2"]


async def test_a_later_page_does_not_look_the_number_up_again() -> None:
    """The record a number names comes first, so only the first window has it."""
    http = world(search__movie=twenty())

    await provider(http).search("movie", "603", limit=5, offset=5)

    assert paths(http) == ["/search/movie"]


async def test_it_skips_a_result_without_a_title_or_number() -> None:
    """It skips a result without a title or number."""
    odd = {
        "results": [{"id": 1}, {"title": "No number"}, "text", {"id": 2, "title": "Ok"}]
    }
    http = world(search__movie=odd)

    found = await provider(http).search("movie", "x")

    assert [c.external_id for c in found] == ["2"]


async def test_it_makes_no_request_for_blank_text() -> None:
    """It makes no request for blank text."""
    http = InMemoryOutboundHttp()

    assert await provider(http).search("movie", "   ") == []
    assert http.requests == []


async def test_it_cuts_very_long_text_before_asking() -> None:
    """It cuts very long text before asking."""
    http = world(search__movie={"results": []})

    await provider(http).search("movie", "x" * (MAX_TEXT + 50))

    assert len(str(http.requests[0].params["query"])) == MAX_TEXT


async def test_it_refuses_a_kind_it_does_not_search() -> None:
    """It refuses a kind it does not search."""
    with pytest.raises(UnknownRecordKindError):
        await provider(InMemoryOutboundHttp()).search("book", "dune")
    with pytest.raises(UnknownRecordKindError):
        await provider(InMemoryOutboundHttp()).fetch("book", "1")


async def test_it_looks_a_record_up_by_a_number_it_was_given_as_tmdb_id() -> None:
    """It looks a record up by a number it was given as tmdb id."""
    http = world(movie__603=fixture("movie"))

    found = await provider(http).search("movie", "tmdb:603")

    assert paths(http) == ["/movie/603"]
    assert [(c.external_id, c.title) for c in found] == [("603", "The Matrix")]


async def test_it_looks_a_record_up_by_a_pasted_address() -> None:
    """It looks a record up by a pasted address."""
    http = world(tv__1396=fixture("tv"))

    found = await provider(http).search(
        "tv", "https://www.themoviedb.org/tv/1396-breaking-bad"
    )

    assert paths(http) == ["/tv/1396"]
    assert found[0].title == "Breaking Bad"


async def test_it_finds_nothing_for_a_number_that_is_not_a_record() -> None:
    """It finds nothing for a number that is not a record."""
    http = InMemoryOutboundHttp()
    url = f"{API}/movie/999"
    http.reply(url, served(url, fixture("missing"), status=404))

    assert await provider(http).search("movie", "tmdb:999") == []


async def test_it_does_not_take_another_kinds_number_for_this_kind() -> None:
    """It does not take another kinds number for this kind."""
    http = InMemoryOutboundHttp()

    found = await provider(http).search(
        "movie", "https://www.themoviedb.org/person/6384-keanu-reeves"
    )

    assert found == []
    assert http.requests == []


async def test_it_also_searches_a_bare_number_as_a_title() -> None:
    """It also searches a bare number as a title."""
    http = world(
        movie__603=fixture("movie"),
        search__movie={
            "results": [
                {"id": 603, "title": "The Matrix"},
                {"id": 7, "title": "603 Days"},
            ]
        },
    )

    found = await provider(http).search("movie", "603")

    assert paths(http) == ["/movie/603", "/search/movie"]
    assert [(c.external_id, c.title) for c in found] == [
        ("603", "The Matrix"),
        ("7", "603 Days"),
    ]


async def test_it_still_searches_a_bare_number_that_is_not_a_record() -> None:
    """It still searches a bare number that is not a record."""
    http = world(search__movie={"results": [{"id": 8, "title": "1984"}]})
    url = f"{API}/movie/1984"
    http.reply(url, served(url, fixture("missing"), status=404))

    found = await provider(http).search("movie", "1984")

    assert [c.title for c in found] == ["1984"]


async def test_it_fetches_a_film_with_its_credits() -> None:
    """It fetches a film with its credits."""
    http = world(movie__603=fixture("movie"))

    record = await provider(http).fetch("movie", "603")

    assert (record.external_id, record.kind) == ("603", "movie")
    fields = record.fields
    assert fields["title"] == "The Matrix"
    assert fields["release_year"] == 1999
    assert fields["runtime"] == 136
    assert fields["genres"] == ["Action", "Science Fiction"]
    assert fields["directors"] == ["Lana Wachowski", "Lilly Wachowski"]
    assert fields["cast"][0] == "Keanu Reeves"
    assert len(fields["cast"]) == 10  # the fixture lists twelve
    assert fields["imdb_id"] == "tt0133093"
    assert fields["url"] == "https://www.themoviedb.org/movie/603"
    request = http.requests[0]
    assert request.params["append_to_response"] == "credits,external_ids"


async def test_it_fetches_a_series() -> None:
    """It fetches a series."""
    http = world(tv__1396=fixture("tv"))

    fields = (await provider(http).fetch("tv", "1396")).fields

    assert fields["name"] == "Breaking Bad"
    assert fields["first_air_year"] == 2008
    assert fields["number_of_seasons"] == 5
    assert fields["creators"] == ["Vince Gilligan"]
    assert fields["networks"] == ["AMC"]
    assert fields["imdb_id"] == "tt0903747"
    assert fields["url"] == "https://www.themoviedb.org/tv/1396"


async def test_it_fetches_a_person_with_their_best_known_work() -> None:
    """It fetches a person with their best known work."""
    http = world(person__6384=fixture("person"))

    fields = (await provider(http).fetch("person", "6384")).fields

    assert fields["name"] == "Keanu Reeves"
    assert fields["birthday"] == "1964-09-02"
    assert fields["imdb_id"] == "nm0000206"
    assert fields["wikidata_id"] == "Q43416"
    assert fields["known_for_department"] == "Acting"
    assert fields["known_for"][:3] == [
        "The Matrix",
        "John Wick",
        "John Wick: Chapter 2",
    ]
    assert len(set(fields["known_for"])) == len(fields["known_for"]) == 8
    assert not any("Tonight Show" in title for title in fields["known_for"])


async def test_it_gives_no_picture_address_in_a_fetched_record() -> None:
    """It gives no picture address in a fetched record."""
    http = world(movie__603=fixture("movie"))

    fields = (await provider(http).fetch("movie", "603")).fields

    assert not any(
        "poster" in key or "image" in key or "photo" in key for key in fields
    )
    addresses = {
        key
        for key, value in fields.items()
        if isinstance(value, str) and value.startswith("http")
    }
    assert addresses <= {"url", "homepage"}


async def test_it_fills_missing_data_with_empty_values() -> None:
    """It fills missing data with empty values."""
    http = world(movie__5={"id": 5, "title": "Bare", "runtime": 0, "tagline": ""})

    fields = (await provider(http).fetch("movie", "5")).fields

    assert fields["title"] == "Bare"
    assert fields["tagline"] is None
    assert fields["runtime"] is None
    assert fields["genres"] == []
    assert fields["cast"] == []
    assert fields["directors"] == []
    assert fields["release_year"] is None


@pytest.mark.parametrize(
    "external_id", ["", "abc", "0", "603/credits", "../603", "603?x=1"]
)
async def test_it_refuses_an_id_that_is_not_a_record_number(external_id: str) -> None:
    """It refuses an id that is not a record number."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).fetch("movie", external_id)
    assert http.requests == []


async def test_it_reports_a_record_that_is_not_there_as_not_found() -> None:
    """It reports a record that is not there as not found."""
    http = InMemoryOutboundHttp()
    url = f"{API}/movie/999"
    http.reply(url, served(url, fixture("missing"), status=404))

    with pytest.raises(NotFoundError):
        await provider(http).fetch("movie", "999")


async def test_it_makes_no_request_and_says_so_when_it_has_no_token() -> None:
    """It makes no request and says so when it has no token."""
    http = InMemoryOutboundHttp()

    for no_token in (None, ""):
        with pytest.raises(ProviderUnavailableError, match="access token") as caught:
            await provider(http, no_token).search("movie", "dune")
        assert caught.value.failure is SourceFailure.KEY_MISSING
        assert provider(http, no_token).has_api_key is False
    assert http.requests == []
    assert provider(http).has_api_key is True


async def test_it_says_the_token_was_not_accepted_when_tmdb_refuses_it() -> None:
    """It says the token was not accepted when tmdb refuses it."""
    http = InMemoryOutboundHttp()
    url = f"{API}/search/movie"
    http.reply(url, served(url, {"status_code": 7}, status=401))

    with pytest.raises(ProviderUnavailableError, match="did not accept") as caught:
        await provider(http).search("movie", "dune")
    assert caught.value.failure is SourceFailure.KEY_REJECTED


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (429, SourceFailure.RATE_LIMITED),
        (500, SourceFailure.UNREACHABLE),
        (503, SourceFailure.UNREACHABLE),
    ],
)
async def test_it_asks_to_try_again_when_tmdb_is_busy_or_down(
    status: int, failure: SourceFailure
) -> None:
    """It asks to try again when tmdb is busy or down, and says which."""
    http = InMemoryOutboundHttp()
    url = f"{API}/search/movie"
    http.reply(url, served(url, b"", status=status))

    with pytest.raises(ProviderUnavailableError, match="Try again later") as caught:
        await provider(http).search("movie", "dune")
    assert caught.value.failure is failure


async def test_it_asks_to_try_again_when_tmdb_cannot_be_reached() -> None:
    """It asks to try again when tmdb cannot be reached."""
    http = InMemoryOutboundHttp()
    http.reply(f"{API}/search/movie", OutboundHttpError(OutboundFailure.NETWORK))

    with pytest.raises(ProviderUnavailableError, match="Try again later"):
        await provider(http).search("movie", "dune")


@pytest.mark.parametrize("body", [b"not json", b"[]", b"3"])
async def test_it_refuses_a_reply_it_cannot_read(body: bytes) -> None:
    """It refuses a reply it cannot read."""
    http = world()
    url = f"{API}/search/movie"
    http.reply(url, served(url, body))

    with pytest.raises(ProviderUnavailableError, match="could not read"):
        await provider(http).search("movie", "dune")


async def test_it_refuses_a_reply_from_another_host() -> None:
    """It refuses a reply from another host."""
    http = InMemoryOutboundHttp()
    url = f"{API}/search/movie"
    http.reply(url, served("https://elsewhere.example/search/movie", {"results": []}))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).search("movie", "dune")


async def test_it_never_writes_the_token_or_the_query_to_the_log() -> None:
    """It never writes the token or the query to the log."""
    http = InMemoryOutboundHttp()
    url = f"{API}/search/movie"
    http.reply(url, served(url, b"", status=401))

    with capture_logs() as logs, pytest.raises(ProviderUnavailableError):
        await provider(http).search("movie", "a private title")

    assert logs
    assert TOKEN not in str(logs)
    assert "a private title" not in str(logs)


async def test_it_returns_a_poster_when_it_is_asked_for_one() -> None:
    """It returns a poster when it is asked for one."""
    http = InMemoryOutboundHttp()
    url = PICTURE.format(ref="abc123.jpg")
    http.reply(
        url,
        OutboundResponse(
            url=url, status=200, headers={"content-type": "image/jpeg"}, body=b"jpeg"
        ),
    )

    found = await provider(http).image("abc123.jpg")

    assert found == ProviderImage(content_type="image/jpeg", data=b"jpeg")
    assert "Authorization" not in http.requests[0].headers


@pytest.mark.parametrize(
    "ref", ["", "abc", "../abc.jpg", "a/b.jpg", "abc.svg", "a b.jpg"]
)
async def test_it_refuses_a_picture_name_that_is_not_plain(ref: str) -> None:
    """It refuses a picture name that is not plain."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).image(ref)
    assert http.requests == []


async def test_it_reports_a_picture_that_is_not_there_as_not_found() -> None:
    """It reports a picture that is not there as not found."""
    http = InMemoryOutboundHttp()
    url = PICTURE.format(ref="gone.jpg")
    http.reply(url, OutboundResponse(url=url, status=404))

    with pytest.raises(NotFoundError):
        await provider(http).image("gone.jpg")


async def test_it_refuses_a_picture_that_is_not_an_image() -> None:
    """It refuses a picture that is not an image."""
    http = InMemoryOutboundHttp()
    url = PICTURE.format(ref="odd.jpg")
    http.reply(
        url,
        OutboundResponse(
            url=url, status=200, headers={"content-type": "text/html"}, body=b"<p>"
        ),
    )

    with pytest.raises(ProviderUnavailableError):
        await provider(http).image("odd.jpg")


async def test_a_person_gets_their_numbers_from_external_ids() -> None:
    """The number is read from `external_ids` when the record has none of its own."""
    body = {
        "id": 9,
        "name": "P",
        "external_ids": {"imdb_id": "nm1", "wikidata_id": "Q1"},
    }
    http = world(person__9=body)

    fields = (await provider(http).fetch("person", "9")).fields

    assert (fields["imdb_id"], fields["wikidata_id"]) == ("nm1", "Q1")


async def test_it_searches_film_collections_and_words_each_by_its_overview() -> None:
    """A collection has no year of its own, so its row is its overview."""
    http = world(search__collection=fixture("search_collection"))

    found = await provider(http).search("collection", "james bond")

    assert found[0].title == "James Bond Collection"
    assert found[0].external_id == "645"
    assert found[0].details[0].startswith("The James Bond Collection")
    assert found[0].image is not None
    assert paths(http) == ["/search/collection"]


async def test_it_looks_a_collection_up_by_its_pasted_address() -> None:
    """The address of a collection page finds that collection alone."""
    http = world(collection__645=fixture("collection"))

    found = await provider(http).search(
        "collection",
        "https://www.themoviedb.org/collection/645-james-bond-collection?language=en-GB",
    )

    assert paths(http) == ["/collection/645"]
    assert [c.title for c in found] == ["James Bond Collection"]


async def test_a_film_address_is_not_taken_for_a_collection() -> None:
    """Films and collections are numbered separately, so the kinds are not mixed."""
    http = InMemoryOutboundHttp()

    found = await provider(http).search(
        "collection", "https://www.themoviedb.org/movie/603-the-matrix"
    )

    assert found == []
    assert http.requests == []


async def test_it_fetches_a_collection_with_its_films_in_the_order_they_came_out() -> (
    None
):
    """The fields list the films by release date, with the years the series spans."""
    http = world(collection__645=fixture("collection"))

    record = await provider(http).fetch("collection", "645")

    fields = record.fields
    assert (record.external_id, record.kind) == ("645", "collection")
    assert fields["name"] == "James Bond Collection"
    assert fields["parts"][0] == "Dr. No"
    assert fields["part_count"] == len(fixture("collection")["parts"])
    assert fields["first_release_year"] == 1962
    assert fields["last_release_year"] >= 2021
    assert fields["url"] == "https://www.themoviedb.org/collection/645"
    assert "append_to_response" not in http.requests[0].params


async def test_a_collection_with_no_films_has_empty_fields_not_an_error() -> None:
    """A bare collection gives an empty list and no years."""
    http = world(collection__7={"id": 7, "name": "Empty"})

    fields = (await provider(http).fetch("collection", "7")).fields

    assert fields["parts"] == []
    assert (fields["part_count"], fields["first_release_year"]) == (0, None)
    assert fields["last_release_year"] is None


@pytest.mark.parametrize(
    ("kind", "found", "address"),
    [
        ("movie", "search_movie", "https://www.themoviedb.org/movie/438631"),
        ("tv", "search_tv", "https://www.themoviedb.org/tv/1396"),
        ("person", "search_person", "https://www.themoviedb.org/person/6384"),
        (
            "collection",
            "search_collection",
            "https://www.themoviedb.org/collection/645",
        ),
    ],
)
async def test_each_result_names_its_own_page_at_tmdb(
    kind: str, found: str, address: str
) -> None:
    """A person can open the record at TMDB, of any kind, before choosing it."""
    http = world(**{f"search__{kind}": fixture(found)})

    results = await provider(http).search(kind, "x")

    assert results[0].url == address


@pytest.mark.parametrize(
    ("kind", "number", "name", "expected"),
    [
        (
            "movie",
            "603",
            "movie",
            ("imdb:tt0133093", "tmdbmovie:603", "wikidata:Q83495"),
        ),
        ("tv", "1396", "tv", ("imdb:tt0903747", "tmdbtv:1396", "wikidata:Q1079")),
        (
            "person",
            "6384",
            "person",
            ("imdb:nm0000206", "tmdbperson:6384", "wikidata:Q43416"),
        ),
    ],
)
async def test_a_fetched_record_carries_the_ids_other_sources_share(
    kind: str, number: str, name: str, expected: tuple[str, ...]
) -> None:
    """The IMDb and Wikidata ids come with the record, at no extra request."""
    http = world(**{f"{kind}__{number}": fixture(name)})

    record = await provider(http).fetch(kind, number)

    assert record.identifiers == expected
    assert len(http.requests) == 1


# A record's page (#1009). The `record_*` fixtures were taken from the live API on
# 2026-12-03 with `append_to_response`, and trimmed: Dune (2021, `/movie/438631`) and
# its collection (`/collection/726871`), Breaking Bad (`/tv/1396`) and Keanu Reeves
# (`/person/6384`, his 30 most voted-for roles and 8 crew credits).


def groups(record: SourceRecord) -> dict[str, RelatedRecords]:
    """The record's linked groups by key."""
    return {group.key: group for group in record.related}


async def test_a_film_s_page_lists_its_people_and_its_collection() -> None:
    """Directed by, Written by, Cast and Part of, from one request."""
    http = world(movie__438631=fixture("record_movie"))

    page = await provider(http).record("movie", "438631")

    assert page.record.title == "Dune"
    assert page.record.external_id == "438631"
    assert page.record.url == "https://www.themoviedb.org/movie/438631"
    assert page.record.image == "v1tRXZ4JtD2Iv6fjkPvT4GiwslV.jpg"
    assert page.record.identifiers == (
        "imdb:tt1160419",
        "tmdbmovie:438631",
        "wikidata:Q60834962",
    )
    assert page.summary is not None
    assert page.summary.startswith("Paul Atreides")
    # The overview is the summary, so it is not repeated, cut short, as a detail line.
    assert page.record.details == ("2021",)
    assert [(g.key, g.label, g.kind) for g in page.related] == [
        ("directors", "Directed by", "person"),
        ("writers", "Written by", "person"),
        ("cast", "Cast", "person"),
        ("collection", "Part of", "collection"),
    ]
    found = groups(page)
    assert [r.title for r in found["directors"].records] == ["Denis Villeneuve"]
    # One entry a person, with every writing job they had.
    writers = {r.title: r.details for r in found["writers"].records}
    assert writers["Frank Herbert"] == ("Novel",)
    assert writers["Denis Villeneuve"] == ("Screenplay",)
    assert len(writers) == len(set(writers))
    first = found["cast"].records[0]
    assert (first.title, first.details, first.external_id) == (
        "Timothée Chalamet",
        ("Paul Atreides",),
        "1190668",
    )
    assert first.url == "https://www.themoviedb.org/person/1190668"
    # What the link says (the part played) is kept apart from the lines that tell
    # records apart.
    assert first.link_detail == "Paul Atreides"
    jobs = {r.title: r.link_detail for r in found["writers"].records}
    assert jobs["Frank Herbert"] == "Novel"
    assert found["directors"].records[0].link_detail is None
    assert first.image == "dFxpwRpmzpVfP1zjluH68DeQhyj.jpg"
    [collection] = found["collection"].records
    assert (collection.title, collection.external_id) == ("Dune Collection", "726871")
    assert paths(http) == ["/movie/438631"]


async def test_a_collection_s_page_lists_its_films_in_the_order_they_came_out() -> None:
    """The films in a collection, with their years, as films."""
    http = world(collection__726871=fixture("record_collection"))

    page = await provider(http).record("collection", "726871")

    assert page.record.title == "Dune Collection"
    [films] = page.related
    assert (films.key, films.label, films.kind) == ("films", "Films", "movie")
    assert [(r.title, r.details[0]) for r in films.records] == [
        ("Dune", "2021"),
        ("Dune: Part Two", "2024"),
        ("Dune: Part Three", "2026"),
    ]


async def test_a_person_s_page_lists_their_films_and_series_most_known_first() -> None:
    """Roles and crew jobs, one entry a title, and no appearances as themselves."""
    http = world(person__6384=fixture("record_person"))

    page = await provider(http).record("person", "6384")

    assert page.record.title == "Keanu Reeves"
    assert page.summary is not None
    found = groups(page)
    assert [(g.key, g.label, g.kind) for g in page.related] == [
        ("films", "Films", "movie"),
        ("series", "TV series", "tv"),
    ]
    films = found["films"].records
    assert (films[0].title, films[0].details) == ("The Matrix", ("1999 · Neo",))
    wick = [r for r in films if r.title == "John Wick"]
    assert len(wick) == 1
    assert wick[0].details == ("2014 · John Wick, Executive Producer",)
    shows = [r.title for r in found["series"].records]
    assert "The Tonight Show Starring Jimmy Fallon" not in shows


async def test_a_person_s_page_lists_every_film_not_only_the_first_few() -> None:
    """A filmography longer than a page of the best is listed whole."""
    body = fixture("record_person")
    cast = [
        {
            "id": 1000 + n,
            "media_type": "movie",
            "title": f"Film {n}",
            "release_date": "2000-01-01",
            "character": f"Part {n}",
            "vote_count": 500 - n,
        }
        for n in range(45)
    ]
    body["combined_credits"] = {"cast": cast, "crew": []}
    http = world(person__6384=body)

    page = await provider(http).record("person", "6384")

    films = groups(page)["films"].records
    assert len(films) == 45
    assert films[0].title == "Film 0"
    assert groups(page)["films"].total is None


async def test_a_filmography_beyond_a_page_says_how_long_it_is() -> None:
    """Only the first are listed, and the count says there are more."""
    body = fixture("record_person")
    body["combined_credits"] = {
        "cast": [
            {
                "id": 1000 + n,
                "media_type": "movie",
                "title": f"Film {n}",
                "release_date": "2000-01-01",
                "character": f"Part {n}",
                "vote_count": 900 - n,
            }
            for n in range(520)
        ],
        "crew": [],
    }
    http = world(person__6384=body)

    page = await provider(http).record("person", "6384")

    films = groups(page)["films"]
    assert len(films.records) == 500
    assert films.total == 520


async def test_a_series_page_lists_who_created_it_and_its_cast() -> None:
    """Created by, then the cast with the parts they play."""
    http = world(tv__1396=fixture("record_tv"))

    page = await provider(http).record("tv", "1396")

    assert page.record.title == "Breaking Bad"
    assert [g.key for g in page.related] == ["creators", "cast"]
    assert [r.title for r in groups(page)["creators"].records] == ["Vince Gilligan"]
    assert groups(page)["cast"].records[0].details == ("Walter White",)


async def test_a_record_s_page_for_a_missing_record_is_not_found() -> None:
    """A number TMDB does not know is not found, as with fetch."""
    http = InMemoryOutboundHttp()
    url = f"{API}/movie/9"
    http.reply(url, served(url, fixture("missing"), status=404))

    with pytest.raises(NotFoundError):
        await provider(http).record("movie", "9")


async def test_a_record_s_page_refuses_an_id_that_is_not_a_number() -> None:
    """Nothing is asked for an id that cannot be a TMDB number."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).record("movie", "../603")
    assert http.requests == []


async def test_a_refusal_carries_how_long_to_wait() -> None:
    """The wait the source asked for reaches the cache that honours it."""
    http = InMemoryOutboundHttp()
    url = f"{API}/search/movie"
    http.reply(
        url, OutboundResponse(url=url, status=429, headers={"retry-after": "30"})
    )

    with pytest.raises(ProviderUnavailableError) as caught:
        await provider(http).search("movie", "dune")

    assert caught.value.retry_after == 30


async def test_an_imdb_id_finds_the_record_of_the_kind() -> None:
    """TMDB's own lookup by another site's id."""
    url = f"{API}/find/nm0000174"
    http = InMemoryOutboundHttp()
    http.reply(url, served(url, fixture("find_person")))

    [found] = await provider(http).find("person", ("imdb:nm0000174",))

    assert (found.external_id, found.title) == ("5576", "Val Kilmer")
    assert found.identifiers == ("imdb:nm0000174", "tmdbperson:5576")
    assert http.requests[0].params["external_source"] == "imdb_id"


async def test_its_own_number_is_read_directly() -> None:
    """No lookup by another id is needed."""
    url = f"{API}/movie/744"
    http = InMemoryOutboundHttp()
    http.reply(url, served(url, {"id": 744, "title": "Top Gun"}))

    [found] = await provider(http).find("movie", ("imdb:tt0092099", "tmdbmovie:744"))

    assert found.identifiers == ("tmdbmovie:744",)
    assert paths(http) == ["/movie/744"]


async def test_a_number_tmdb_no_longer_has_falls_back_to_the_imdb_id() -> None:
    """A bridge can be out of date."""
    http = InMemoryOutboundHttp()
    gone, by_id = f"{API}/movie/1", f"{API}/find/tt0092099"
    http.reply(gone, served(gone, b"", status=404))
    http.reply(by_id, served(by_id, {"movie_results": [{"id": 744, "title": "T"}]}))

    [found] = await provider(http).find("movie", ("imdb:tt0092099", "tmdbmovie:1"))

    assert found.external_id == "744"


@pytest.mark.parametrize(
    ("kind", "ids"),
    [
        ("collection", ("imdb:tt0092099",)),
        ("movie", ("imdb:nm0000174", "tmdbtv:1396", "isbn:9780441172719")),
    ],
)
async def test_ids_tmdb_cannot_look_up_ask_nothing(
    kind: str, ids: tuple[str, ...]
) -> None:
    """Not even a missing token is complained about."""
    http = InMemoryOutboundHttp()

    assert await provider(http, token=None).find(kind, ids) == []
    assert http.requests == []


def test_tmdb_says_its_pictures_may_be_saved() -> None:
    """Its terms treat a picture as they treat text, which is already kept."""
    assert provider(world()).info.pictures_saveable is True


LARGE_PICTURE = "https://image.tmdb.org/t/p/w780/{ref}"


async def test_it_returns_a_poster_at_the_size_worth_keeping() -> None:
    """A poster to save is fetched larger than the small one a result shows."""
    http = InMemoryOutboundHttp()
    url = LARGE_PICTURE.format(ref="abc123.jpg")
    http.reply(
        url,
        OutboundResponse(
            url=url, status=200, headers={"content-type": "image/jpeg"}, body=b"big"
        ),
    )

    found = await provider(http).large_image("abc123.jpg")

    assert found == ProviderImage(content_type="image/jpeg", data=b"big")
    assert [r.url for r in http.requests] == [url]
    assert "Authorization" not in http.requests[0].headers


@pytest.mark.parametrize("ref", ["", "../abc.jpg", "a/b.jpg", "abc.svg"])
async def test_it_asks_for_no_large_picture_by_a_name_that_is_not_plain(
    ref: str,
) -> None:
    """The same rule as for the small picture: nothing odd is ever requested."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).large_image(ref)
    assert http.requests == []


async def test_it_reports_a_large_picture_that_is_not_there_or_not_an_image() -> None:
    """A missing one is not found; one that is not a picture is unavailable."""
    http = InMemoryOutboundHttp()
    gone = LARGE_PICTURE.format(ref="gone.jpg")
    odd = LARGE_PICTURE.format(ref="odd.jpg")
    http.reply(gone, OutboundResponse(url=gone, status=404))
    http.reply(
        odd,
        OutboundResponse(
            url=odd, status=200, headers={"content-type": "text/html"}, body=b"<p>"
        ),
    )

    with pytest.raises(NotFoundError):
        await provider(http).large_image("gone.jpg")
    with pytest.raises(ProviderUnavailableError):
        await provider(http).large_image("odd.jpg")


async def test_a_fetched_record_names_its_picture_by_reference() -> None:
    """The reference is the file name, as a search result's is, never a URL."""
    http = world(movie__603=fixture("movie"))

    record = await provider(http).fetch("movie", "603")

    assert record.image is not None
    assert "/" not in record.image
    assert record.image.endswith(".jpg")


def _aggregate(count: int) -> dict[str, Any]:
    """A series' whole-run cast: `count` people, each with the parts played."""
    return {
        "cast": [
            {
                "id": 9000 + n,
                "name": f"Actor {n}",
                "order": n,
                "profile_path": None,
                "roles": [
                    {"character": f"Alpha {n}", "episode_count": 3},
                    {"character": f"Zed {n}", "episode_count": 9},
                ],
            }
            for n in reversed(range(count))
        ]
    }


async def test_a_series_cast_is_its_whole_run_not_just_the_latest_season() -> None:
    """TMDB's plain credits are one season's; the whole run's are asked for as well."""
    body = {**fixture("tv"), "aggregate_credits": _aggregate(12)}
    http = world(tv__1396=body)

    fields = (await provider(http).fetch("tv", "1396")).fields

    # In billing order, up to the usual length, from the whole run.
    assert fields["cast"] == [f"Actor {n}" for n in range(10)]
    assert http.requests[0].params["append_to_response"] == (
        "credits,aggregate_credits,external_ids"
    )


async def test_a_series_without_a_whole_run_cast_falls_back_to_its_credits() -> None:
    """An empty or missing aggregate changes nothing about what was there."""
    plain = (await provider(world(tv__1396=fixture("tv"))).fetch("tv", "1396")).fields
    empty = {**fixture("tv"), "aggregate_credits": {"cast": []}}
    same = (await provider(world(tv__1396=empty)).fetch("tv", "1396")).fields

    assert same["cast"] == plain["cast"]
    assert plain["cast"]


async def test_a_series_page_lists_the_whole_run_cast_with_the_parts_played() -> None:
    """The related cast group draws from the whole run, most played part first."""
    body = {**fixture("record_tv"), "aggregate_credits": _aggregate(25)}
    http = world(tv__1396=body)

    page = await provider(http).record("tv", "1396")

    [cast] = [g for g in page.related if g.key == "cast"]
    assert [p.title for p in cast.records][:3] == ["Actor 0", "Actor 1", "Actor 2"]
    assert len(cast.records) == 20  # the group's usual length
    # The part played most often comes first, and the rest follow.
    assert cast.records[0].link_detail == "Zed 0, Alpha 0"


def episode(number: int, **extra: object) -> dict[str, Any]:
    """An episode of season 2 as TMDB writes one."""
    return {
        "id": 900 + number,
        "name": f"Episode {number}",
        "season_number": 2,
        "episode_number": number,
        "air_date": "2009-03-08",
        "runtime": 47,
        "overview": "It goes on.",
        "still_path": f"/still{number}.jpg",
        **extra,
    }


SERIES: dict[str, Any] = {
    "id": 1396,
    "name": "Breaking Bad",
    "networks": [{"name": "AMC"}, {}],
    "seasons": [
        {"season_number": 0, "name": "Specials"},
        {
            "season_number": 2,
            "name": "Season 2",
            "air_date": "2009-03-08",
            "episode_count": 13,
            "overview": "Deeper in.",
            "poster_path": "/two.jpg",
        },
        {"name": "Unnumbered"},
    ],
    "season/2": {"episodes": [episode(1), episode(2), {}]},
}


def series_world(body: dict[str, Any] = SERIES) -> InMemoryOutboundHttp:
    """TMDB knowing one series, found by name."""
    return world(
        search__tv={"results": [{"id": 1396, "name": "Breaking Bad"}]}, tv__1396=body
    )


@pytest.mark.parametrize(
    ("kind", "text", "found"),
    [
        ("season", "Breaking Bad", ["1396-0", "1396-2"]),
        ("season", "Breaking Bad S2", ["1396-2"]),
        ("season", "Breaking Bad series 9", []),
        ("episode", "Breaking Bad S02", ["1396-2-1", "1396-2-2"]),
        ("episode", "Breaking Bad 2x02", ["1396-2-2"]),
    ],
)
async def test_seasons_and_episodes_are_found_by_their_series(
    kind: str, text: str, found: list[str]
) -> None:
    """The series by name, then it and the season in one request."""
    http = series_world()

    result = await provider(http).search(kind, text)

    assert [c.external_id for c in result] == found
    assert paths(http) == ["/search/tv", "/tv/1396"]


async def test_episodes_with_no_season_number_are_the_first_seasons() -> None:
    """One season is read, not the whole run."""
    http = series_world()

    await provider(http).search("episode", "Breaking Bad")

    assert http.requests[1].params == {
        "language": "en-GB",
        "append_to_response": "season/1",
    }


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("season", "tmdb:1396"),
        ("season", "tv/1396 S2"),
        (
            "episode",
            "https://www.themoviedb.org/tv/1396-breaking-bad/season/2/episode/2",
        ),
        ("season", "https://www.themoviedb.org/tv/1396/season/2"),
    ],
)
async def test_a_pasted_address_or_number_skips_the_search(
    kind: str, text: str
) -> None:
    """The series is already known."""
    http = series_world()

    assert await provider(http).search(kind, text)
    assert paths(http) == ["/tv/1396"]


async def test_a_season_and_an_episode_say_which_they_are() -> None:
    """A season carries its series' name, an episode its numbers."""
    source = provider(series_world())

    [two] = await source.search("season", "Breaking Bad S2")
    [first] = await source.search("episode", "Breaking Bad S2E1")

    assert (two.title, two.details, two.image) == (
        "Breaking Bad: Season 2",
        ("2009 · 13 episodes", "Deeper in."),
        "two.jpg",
    )
    assert (first.title, first.details[0], first.url) == (
        "Episode 1",
        "Breaking Bad · S02E01 · 2009",
        "https://www.themoviedb.org/tv/1396/season/2/episode/1",
    )


async def test_parts_that_cannot_be_found_are_none() -> None:
    """No such series, another kind's address, or a number TMDB has no series for."""
    nothing = world(search__tv={"results": []})
    gone = InMemoryOutboundHttp()
    gone.reply(f"{API}/tv/5", served(f"{API}/tv/5", {}, 404))
    silent = InMemoryOutboundHttp()

    assert await provider(nothing).search("season", "Nothing") == []
    assert await provider(gone).search("season", "tmdb:5") == []
    assert await provider(silent).search("season", "movie/603") == []
    assert await provider(silent).find("episode", ["imdb:tt0000001"]) == []
    assert silent.requests == []


async def test_a_season_and_an_episode_are_fetched_in_one_request() -> None:
    """Named as other TV is."""
    http = series_world()

    season = await provider(http).fetch("season", "1396-2")
    one = await provider(http).fetch("episode", "1396-2-1")

    assert season.fields == {
        "url": "https://www.themoviedb.org/tv/1396/season/2",
        "name": "Breaking Bad: Season 2",
        "series": "Breaking Bad",
        "season_number": 2,
        "overview": "Deeper in.",
        "air_date": "2009-03-08",
        "air_year": 2009,
        "number_of_episodes": 13,
        "networks": ["AMC"],
    }
    assert (one.fields["series"], one.fields["episode_number"]) == ("Breaking Bad", 1)
    assert (one.fields["runtime"], one.image) == (47, "still1.jpg")
    assert paths(http) == ["/tv/1396", "/tv/1396"]


async def test_a_season_page_links_its_series_and_episodes() -> None:
    """And an episode page its series and season."""
    source = provider(series_world())

    season = await source.record("season", "1396-2")
    one = await source.record("episode", "1396-2-1")

    assert (season.summary, season.record.details) == (
        "Deeper in.",
        ("2009 · 13 episodes",),
    )
    assert [(g.key, len(g.records)) for g in season.related] == [
        ("series", 1),
        ("episodes", 2),
    ]
    assert [(g.key, g.records[0].external_id) for g in one.related] == [
        ("series", "1396"),
        ("season", "1396-2"),
    ]


@pytest.mark.parametrize(
    ("count", "listed", "total"), [(91, 91, None), (501, 500, 501)]
)
async def test_a_long_season_lists_every_episode_or_says_how_many(
    count: int, listed: int, total: int | None
) -> None:
    """A season of specials runs past fifty."""
    episodes = [episode(n) for n in range(1, count + 1)]
    body = {**SERIES, "season/2": {"episodes": episodes}}

    page = await provider(series_world(body)).record("season", "1396-2")

    [group] = [g for g in page.related if g.key == "episodes"]
    assert (len(group.records), group.total) == (listed, total)


async def test_a_series_page_lists_its_seasons() -> None:
    """With the cast and creators."""
    source = provider(series_world())

    page = await source.record("tv", "1396")

    assert [c.external_id for c in page.related[-1].records] == ["1396-0", "1396-2"]


@pytest.mark.parametrize(
    ("kind", "number"),
    [
        ("season", "1396"),
        ("season", "1396-9"),
        ("season", "5-1"),
        ("episode", "1396-2-9"),
        ("episode", "1396-2"),
    ],
)
async def test_a_missing_part_is_not_found(kind: str, number: str) -> None:
    """A bad number, or one the series does not have."""
    http = series_world()
    http.reply(f"{API}/tv/5", served(f"{API}/tv/5", {}, 404))

    with pytest.raises(NotFoundError):
        await provider(http).fetch(kind, number)


async def test_an_episode_with_no_name_is_unreadable() -> None:
    """It could not be shown."""
    body = {**SERIES, "season/2": {"episodes": [episode(1, name=None)]}}

    with pytest.raises(ProviderUnavailableError):
        await provider(series_world(body)).record("episode", "1396-2-1")
