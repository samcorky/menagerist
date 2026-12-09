"""The Open Library provider, over recorded responses (no network).

Fixtures in `fixtures/open_library/` were taken from the live API on 2026-11-30 and
trimmed to the fields the provider reads; the search fixtures' edition `isbn` and
`publisher` were added from the live API on 2026-12-02:

- `isbn_search.json`: /search.json?q=isbn:9780140328721&limit=1, with `editions`
- `search_fox.json`: the same fields for q=fantastic mr fox, limit 2
- `edition_full.json`: /books/OL7353617M.json
- `work_full.json`: /search.json?q=edition_key:OL7353617M&fields=author_name,subject
- `edition_sparse.json`, `work_sparse.json`: the same for OL43684247M (no authors)
- `edition_redirect.json`, `edition_deleted.json` are hand written from Open Library's
  documented record types (`/type/redirect` with a `location`, `/type/delete`), since no
  live example was found.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from structlog.testing import capture_logs

from app.modules.enrichment.adapters.providers.open_library_provider import (
    MAX_TEXT,
    OpenLibraryProvider,
)
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import ProviderImage
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
    RecordedRequest,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).parent / "fixtures" / "open_library"
SEARCH_URL = "https://openlibrary.org/search.json"
FOX = "OL7353617M"


def edition_url(olid: str) -> str:
    """The address of an edition record."""
    return f"https://openlibrary.org/books/{olid}.json"


def fixture(name: str) -> bytes:
    """A recorded response body."""
    return (FIXTURES / name).read_bytes()


def served(
    url: str, body: bytes | dict[str, Any], status: int = 200
) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for a dict)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return OutboundResponse(url=url, status=status, body=raw)


def provider(http: InMemoryOutboundHttp) -> OpenLibraryProvider:
    """The provider over a client that serves recorded replies."""
    return OpenLibraryProvider(http)


def fox_world() -> InMemoryOutboundHttp:
    """Open Library as it answers for the Fantastic Mr. Fox edition."""
    http = InMemoryOutboundHttp()
    http.reply(edition_url(FOX), served(edition_url(FOX), fixture("edition_full.json")))
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("work_full.json")))
    return http


def test_it_describes_itself_as_a_key_free_book_source() -> None:
    """The provider key names its settings group, `enrichment_open_library`."""
    info = provider(InMemoryOutboundHttp()).info

    assert (info.key, info.label, info.needs_api_key) == (
        "open_library",
        "Open Library",
        False,
    )
    assert [(k.key, k.label) for k in info.kinds] == [
        ("book", "Books"),
        ("author", "Authors"),
    ]
    assert info.attribution is not None
    assert "Open Library" in info.attribution
    assert "Internet Archive" in info.attribution
    assert info.website == "https://openlibrary.org"


# --- search -----------------------------------------------------------------------


async def test_an_isbn_with_hyphens_searches_by_isbn_in_one_request() -> None:
    """A valid ISBN goes to the same search, as `isbn:<digits>`, once."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("isbn_search.json")))

    found = await provider(http).search("book", "978-0-14-032872-1")

    assert len(http.requests) == 1
    assert http.requests[0].url == SEARCH_URL
    assert http.requests[0].params["q"] == "isbn:9780140328721"
    assert "editions" in str(http.requests[0].params["fields"])
    assert [(c.external_id, c.title, c.details) for c in found] == [
        (
            FOX,
            "Fantastic Mr. Fox",
            ("Roald Dahl · 1988", "Puffin", "ISBN 9780140328721"),
        )
    ]
    assert found[0].identifiers == ("isbn:9780140328721", "olwork:OL45804W")


async def test_a_lower_case_x_isbn_10_is_normalised() -> None:
    """The check digit X is sent upper case."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "080442957x")

    assert http.requests[0].params["q"] == "isbn:080442957X"


async def test_an_isbn_shaped_number_with_a_bad_check_digit_is_searched_as_text() -> (
    None
):
    """A number that only looks like an ISBN is not looked up as one."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "9780140328722")

    assert http.requests[0].params["q"] == "9780140328722"


async def test_a_title_search_lists_candidates_with_the_best_edition() -> None:
    """The edition is the first listed under the work, not edition_key[0]."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("search_fox.json")))

    found = await provider(http).search("book", "fantastic mr fox", limit=2)

    assert http.requests[0].params["q"] == "fantastic mr fox"
    assert [(c.external_id, c.details) for c in found] == [
        ("OL28339143M", ("Roald Dahl · 2009", "Puffin Books", "ISBN 9780141327761")),
        ("OL26961586M", ("Wes Anderson · 2016",)),
    ]
    # Each edition's ISBN-10 and ISBN-13 are one identifier; one with none has none.
    assert [c.identifiers for c in found] == [
        ("isbn:9780141327761", "olwork:OL45804W"),
        ("olwork:OL19748534W",),
    ]


async def test_a_candidate_lists_its_author_publisher_and_isbn_as_separate_lines() -> (
    None
):
    """The row can show each on its own line, and leaves out what is not known."""
    http = InMemoryOutboundHttp()
    body = {
        "docs": [
            {
                "key": "/works/OL893414W",
                "title": "Dune",
                "author_name": ["Frank Herbert"],
                "first_publish_year": 1965,
                "editions": {
                    "docs": [
                        {
                            "key": "/books/OL7500941M",
                            "title": "Dune",
                            "publish_year": [1978],
                            "publisher": ["Berkley", "Ace"],
                            "isbn": ["9780425038918", "0425038912"],
                            "cover_i": 9705237,
                        }
                    ]
                },
            },
            {
                "key": "/works/OL2W",
                "title": "Bare",
                "editions": {"docs": [{"key": "/books/OL2M"}]},
            },
        ]
    }
    http.reply(SEARCH_URL, served(SEARCH_URL, body))

    found = await provider(http).search("book", "dune")

    assert [c.details for c in found] == [
        ("Frank Herbert · 1978", "Berkley", "ISBN 9780425038918"),
        (),
    ]
    assert [c.image for c in found] == ["9705237", None]
    assert "editions.publisher" in str(http.requests[0].params["fields"])
    assert "editions.isbn" in str(http.requests[0].params["fields"])


async def test_a_work_with_no_edition_is_left_out() -> None:
    """Without an edition there is nothing to fetch, so the result is not offered."""
    http = InMemoryOutboundHttp()
    body = {
        "docs": [
            {
                "key": "/works/OL1W",
                "title": "Orphan",
                "editions": {"numFound": 0, "docs": []},
            },
            {"key": "/works/OL2W", "title": "No editions field"},
        ]
    }
    http.reply(SEARCH_URL, served(SEARCH_URL, body))

    assert await provider(http).search("book", "orphan") == []


@pytest.mark.parametrize("key", ["/books/OL1M", "OL1M"])
async def test_a_key_with_or_without_its_prefix_gives_the_same_id(key: str) -> None:
    """The documentation shows both forms, so either is read."""
    http = InMemoryOutboundHttp()
    body = {"docs": [{"title": "A", "editions": {"docs": [{"key": key}]}}]}
    http.reply(SEARCH_URL, served(SEARCH_URL, body))

    found = await provider(http).search("book", "a")

    assert [c.external_id for c in found] == ["OL1M"]


@pytest.mark.parametrize("text", ["", "   ", "\n"])
async def test_blank_text_makes_no_request(text: str) -> None:
    """There is nothing to look for, so nothing is asked."""
    http = InMemoryOutboundHttp()

    assert await provider(http).search("book", text) == []
    assert http.requests == []


async def test_text_is_cut_to_200_characters() -> None:
    """A pasted page cannot become a huge query."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "a" * 5000)

    assert http.requests[0].params["q"] == "a" * MAX_TEXT


@pytest.mark.parametrize(("asked", "sent"), [(0, 1), (-3, 1), (7, 7), (500, 40)])
async def test_the_limit_is_clamped_to_one_to_forty(asked: int, sent: int) -> None:
    """Open Library is never asked for an unbounded page."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "dune", limit=asked)

    assert http.requests[0].params["limit"] == sent


async def test_awkward_text_is_a_parameter_not_part_of_the_url() -> None:
    """The client encodes parameters; the address never carries the text."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))
    text = "Fahrenheit 451 & more #1 éè 日本"

    await provider(http).search("book", text)

    assert http.requests[0].url == SEARCH_URL
    assert http.requests[0].params["q"] == text


async def test_it_asks_for_a_bounded_reply_and_never_as_an_administrator_address() -> (
    None
):
    """The response cap is set and the address is never marked admin configured."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "dune")

    assert http.requests[0].max_bytes == 1_048_576
    assert http.requests[0].admin_configured is False


# --- fetch ------------------------------------------------------------------------


async def test_fetch_makes_two_requests_and_maps_the_full_record() -> None:
    """The edition record and the work's names and subjects make one record."""
    http = fox_world()

    record = await provider(http).fetch("book", FOX)

    assert [r.url for r in http.requests] == [edition_url(FOX), SEARCH_URL]
    assert http.requests[1].params["q"] == f"edition_key:{FOX}"
    assert (record.external_id, record.kind) == (FOX, "book")
    fields = record.fields
    assert fields["title"] == "Fantastic Mr. Fox"
    assert fields["subtitle"] is None
    assert fields["authors"] == ["Roald Dahl"]
    assert fields["publishers"] == ["Puffin"]
    assert fields["publish_date"] == "October 1, 1988"
    assert fields["publish_year"] == 1988
    assert fields["page_count"] == 96
    assert fields["isbn_13"] == "9780140328721"
    assert fields["isbn_10"] == "0140328726"
    assert fields["subjects"][:2] == ["Animals", "Hunger"]
    assert len(fields["subjects"]) <= 20
    assert fields["cover_url"] == "https://covers.openlibrary.org/b/id/15152634-L.jpg"
    assert fields["url"] == f"https://openlibrary.org/books/{FOX}"


async def test_fetch_of_a_sparse_edition_has_empty_fields() -> None:
    """No authors and no cover is normal; the fields are empty, not missing."""
    http = InMemoryOutboundHttp()
    sparse = "OL43684247M"
    http.reply(
        edition_url(sparse), served(edition_url(sparse), fixture("edition_sparse.json"))
    )
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("work_sparse.json")))

    fields = (await provider(http).fetch("book", sparse)).fields

    assert fields["authors"] == []
    assert fields["cover_url"] is None
    assert fields["page_count"] == 108
    assert fields["publish_year"] == 1985
    assert fields["subjects"]


async def test_a_cover_id_of_minus_one_is_no_cover() -> None:
    """Open Library lists -1 for a deleted cover; it never becomes a URL."""
    http = fox_world()
    edition = json.loads(fixture("edition_full.json"))
    edition["covers"] = [-1]
    http.reply(edition_url(FOX), served(edition_url(FOX), edition))

    assert (await provider(http).fetch("book", FOX)).fields["cover_url"] is None


async def test_fetch_with_no_work_found_still_returns_the_edition() -> None:
    """A missing work only means no authors or subjects, not an error."""
    http = fox_world()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    fields = (await provider(http).fetch("book", FOX)).fields

    assert (fields["title"], fields["authors"], fields["subjects"]) == (
        "Fantastic Mr. Fox",
        [],
        [],
    )


async def test_a_merged_edition_is_followed_once() -> None:
    """A redirect record leads to the edition it was merged into."""
    http = fox_world()
    http.reply(
        "https://openlibrary.org/books/OL1M.json",
        served(
            "https://openlibrary.org/books/OL1M.json", fixture("edition_redirect.json")
        ),
    )

    record = await provider(http).fetch("book", "OL1M")

    assert record.external_id == FOX
    assert record.fields["title"] == "Fantastic Mr. Fox"
    assert [r.url for r in http.requests][:2] == [
        "https://openlibrary.org/books/OL1M.json",
        edition_url(FOX),
    ]


async def test_a_redirect_to_something_that_is_not_an_edition_is_refused() -> None:
    """The location is checked before it is followed."""
    http = InMemoryOutboundHttp()
    url = "https://openlibrary.org/books/OL1M.json"
    body = {"type": {"key": "/type/redirect"}, "location": "/authors/OL1A"}
    http.reply(url, served(url, body))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).fetch("book", "OL1M")
    assert len(http.requests) == 1


async def test_a_redirect_loop_is_cut_after_one_hop() -> None:
    """A second redirect is not followed."""
    http = InMemoryOutboundHttp()
    first = "https://openlibrary.org/books/OL1M.json"
    http.reply(first, served(first, fixture("edition_redirect.json")))
    http.reply(
        edition_url(FOX), served(edition_url(FOX), fixture("edition_redirect.json"))
    )

    with pytest.raises(ProviderUnavailableError):
        await provider(http).fetch("book", "OL1M")
    assert len(http.requests) == 2


async def test_a_deleted_edition_is_not_found() -> None:
    """Open Library keeps a deleted record's key; it holds no book."""
    http = InMemoryOutboundHttp()
    url = "https://openlibrary.org/books/OL2M.json"
    http.reply(url, served(url, fixture("edition_deleted.json")))

    with pytest.raises(NotFoundError):
        await provider(http).fetch("book", "OL2M")


async def test_fetch_of_an_unknown_edition_is_not_found() -> None:
    """A 404 on the edition is not found, and the second request is never made."""
    http = InMemoryOutboundHttp()
    url = edition_url("OL9M")
    http.reply(url, served(url, b"{}", status=404))

    with pytest.raises(NotFoundError):
        await provider(http).fetch("book", "OL9M")
    assert len(http.requests) == 1


@pytest.mark.parametrize(
    "bad_id", ["../etc/passwd", "OL1W", "", "ol1m", "OL1M/extra", "9780140328721"]
)
async def test_fetch_rejects_an_id_that_is_not_an_edition_id_without_a_request(
    bad_id: str,
) -> None:
    """Only an edition id is put in a path, so nothing else can reach the address."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).fetch("book", bad_id)
    assert http.requests == []


async def test_a_kind_it_does_not_search_is_refused() -> None:
    """Open Library searches books; asking for movies is a validation error."""
    http = InMemoryOutboundHttp()

    with pytest.raises(UnknownRecordKindError):
        await provider(http).search("movie", "x")
    with pytest.raises(UnknownRecordKindError):
        await provider(http).fetch("movie", FOX)
    assert http.requests == []


# --- failures ---------------------------------------------------------------------

SECRET = "secret-query-text"
REFUSALS = {
    "timeout": OutboundFailure.TIMEOUT,
    "network": OutboundFailure.NETWORK,
    "too_large": OutboundFailure.TOO_LARGE,
    "blocked": OutboundFailure.BLOCKED_ADDRESS,
}
KINDS = [
    *REFUSALS,
    "rate_limited",
    "server_error",
    "forbidden",
    "html_page",
    "json_list",
    "other_host",
]


def failing(kind: str, url: str) -> OutboundHttpError | OutboundResponse:
    """What Open Library (or the network) does for each way a request can go wrong."""
    if kind in REFUSALS:
        return OutboundHttpError(REFUSALS[kind])
    return {
        "rate_limited": served(url, {}, status=429),
        "server_error": served(url, {}, status=503),
        "forbidden": served(url, {}, status=403),
        "html_page": served(url, b"<html>oops</html>"),
        "json_list": served(url, b"[]"),
        "other_host": served(
            "https://evil.example/search.json", fixture("work_full.json")
        ),
    }[kind]


@pytest.mark.parametrize("kind", KINDS)
async def test_search_failures_are_one_friendly_error_that_hides_the_query(
    kind: str,
) -> None:
    """Slow, down, rate limited or unreadable: one calm error, never the query."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, failing(kind, SEARCH_URL))

    with pytest.raises(ProviderUnavailableError) as raised:
        await provider(http).search("book", SECRET)

    assert SECRET not in str(raised.value)
    assert "Open Library" in str(raised.value)


@pytest.mark.parametrize("kind", KINDS)
async def test_a_failing_edition_request_is_one_friendly_error(kind: str) -> None:
    """The first request of a fetch fails: no record, and the second is not made."""
    http = fox_world()
    http.reply(edition_url(FOX), failing(kind, edition_url(FOX)))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).fetch("book", FOX)
    assert len(http.requests) == 1


@pytest.mark.parametrize("kind", KINDS)
async def test_a_failing_second_request_returns_no_half_filled_record(
    kind: str,
) -> None:
    """If the work lookup fails the whole fetch fails, not a record without authors."""
    http = fox_world()
    http.reply(SEARCH_URL, failing(kind, SEARCH_URL))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).fetch("book", FOX)
    assert len(http.requests) == 2


async def test_a_deeply_nested_reply_is_an_unreadable_reply_not_a_crash() -> None:
    """Python raises RecursionError on this; it must still be one calm error."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, b"[" * 200_000))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).search("book", "dune")


@pytest.mark.parametrize(
    "kind", ["html_page", "json_list", "other_host", "rate_limited", "timeout"]
)
async def test_every_failure_is_logged_without_the_query(kind: str) -> None:
    """A failure leaves a log line to go on, and the line never carries the query."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, failing(kind, SEARCH_URL))

    with capture_logs() as logs, pytest.raises(ProviderUnavailableError):
        await provider(http).search("book", SECRET)

    warnings = [entry for entry in logs if entry["log_level"] == "warning"]
    assert warnings
    assert SECRET not in json.dumps(warnings, default=str)


async def test_a_merge_served_as_an_http_redirect_gives_the_id_it_ended_on() -> None:
    """If Open Library redirects over HTTP, the record belongs to the final id."""
    http = fox_world()
    asked = "https://openlibrary.org/books/OL1M.json"
    http.reply(asked, served(edition_url(FOX), fixture("edition_full.json")))

    record = await provider(http).fetch("book", "OL1M")

    assert record.external_id == FOX
    assert record.fields["url"] == f"https://openlibrary.org/books/{FOX}"
    assert http.requests[1].params["q"] == f"edition_key:{FOX}"


@pytest.mark.parametrize("bad_id", ["OL\uff11M", "OL\u0661M", "OL" + "1" * 13 + "M"])
async def test_an_edition_id_is_ascii_digits_of_a_bounded_length(bad_id: str) -> None:
    """Full-width, Arabic-Indic and absurdly long digit runs never reach a path."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).fetch("book", bad_id)
    assert http.requests == []


async def test_a_result_with_no_title_anywhere_is_left_out() -> None:
    """A row the person cannot read is worse than no row."""
    http = InMemoryOutboundHttp()
    body = {
        "docs": [
            {"editions": {"docs": [{"key": "/books/OL1M"}]}},
            {"title": "Has a title", "editions": {"docs": [{"key": "/books/OL2M"}]}},
            {"title": "", "editions": {"docs": [{"key": "/books/OL3M", "title": ""}]}},
        ]
    }
    http.reply(SEARCH_URL, served(SEARCH_URL, body))

    found = await provider(http).search("book", "x")

    assert [(c.external_id, c.title) for c in found] == [("OL2M", "Has a title")]


# --- covers -----------------------------------------------------------------------

COVER_URL = "https://covers.openlibrary.org/b/id/9705237-M.jpg"
ARCHIVE_URL = "https://ia800000.us.archive.org/1/items/covers_0009/covers_0009_70.jpg"


def picture(
    body: bytes = b"jpeg bytes", *, kind: str = "image/jpeg", status: int = 200
) -> OutboundResponse:
    """A reply from the Internet Archive, where Open Library's covers are served."""
    return OutboundResponse(
        url=ARCHIVE_URL, status=status, headers={"content-type": kind}, body=body
    )


async def test_a_cover_is_fetched_by_its_id_even_after_a_redirect() -> None:
    """The medium cover comes back as the bytes and type the archive sent."""
    http = InMemoryOutboundHttp()
    http.reply(COVER_URL, picture(b"cover bytes"))

    image = await provider(http).image("9705237")

    assert image == ProviderImage(content_type="image/jpeg", data=b"cover bytes")
    assert [r.url for r in http.requests] == [COVER_URL]


@pytest.mark.parametrize(
    "ref", ["", "abc", "12.5", "-1", "9705237/../x", "9705237-L.jpg", "1" * 13]
)
async def test_a_reference_that_is_not_a_cover_id_is_never_asked_for(ref: str) -> None:
    """Only digits reach the address, so nothing else can be requested."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).image(ref)

    assert http.requests == []


async def test_a_cover_that_is_not_there_is_not_found() -> None:
    """Open Library answers 404 for an id with no cover."""
    http = InMemoryOutboundHttp()
    http.reply(COVER_URL, picture(b"", status=404))

    with pytest.raises(NotFoundError):
        await provider(http).image("9705237")


@pytest.mark.parametrize("kind", ["text/html", "application/json", ""])
async def test_a_reply_that_is_not_a_picture_is_refused(kind: str) -> None:
    """Whatever the archive sends is served only if it says it is a picture."""
    http = InMemoryOutboundHttp()
    http.reply(COVER_URL, picture(b"<html>", kind=kind))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).image("9705237")


async def test_a_cover_that_cannot_be_fetched_is_reported_as_unavailable() -> None:
    """A network failure is the source being unavailable, not a missing cover."""
    http = InMemoryOutboundHttp()
    http.reply(COVER_URL, OutboundHttpError(OutboundFailure.TIMEOUT))

    with pytest.raises(ProviderUnavailableError):
        await provider(http).image("9705237")


AUTHOR_SEARCH_URL = "https://openlibrary.org/search/authors.json"
DAHL = "OL34184A"
DAHL_PHOTO = f"https://covers.openlibrary.org/a/olid/{DAHL}-M.jpg"


def author_url(olid: str) -> str:
    """The address of an author record."""
    return f"https://openlibrary.org/authors/{olid}.json"


async def test_authors_are_searched_by_name_and_worded_as_people() -> None:
    """A name finds authors, with their years and best-known work."""
    http = InMemoryOutboundHttp()
    http.reply(
        AUTHOR_SEARCH_URL,
        served(AUTHOR_SEARCH_URL, fixture("author_search.json")),
    )

    found = await provider(http).search("author", "roald dahl")

    assert found[0].external_id == DAHL
    assert found[0].title == "Roald Dahl"
    assert found[0].details[0] == "1916 to 1990"
    assert found[0].details[1].startswith("Known for ")
    assert found[0].image == DAHL
    assert http.requests[0].params["q"] == "roald dahl"


async def test_an_author_with_no_dates_shows_only_what_is_known() -> None:
    """Missing years leave the line out rather than showing a gap."""
    http = InMemoryOutboundHttp()
    body = {"docs": [{"key": "OL1A", "name": "Someone", "work_count": 3}]}
    http.reply(AUTHOR_SEARCH_URL, served(AUTHOR_SEARCH_URL, body))

    found = await provider(http).search("author", "someone")

    assert found[0].details == ("3 works",)


@pytest.mark.parametrize("pasted", [DAHL, DAHL.lower(), f"  {DAHL} "])
async def test_an_authors_id_goes_straight_to_the_author(pasted: str) -> None:
    """Pasting an OL id looks up that author alone, with no name search."""
    http = InMemoryOutboundHttp()
    http.reply(author_url(DAHL), served(author_url(DAHL), fixture("author_full.json")))

    found = await provider(http).search("author", pasted)

    assert [r.url for r in http.requests] == [author_url(DAHL)]
    assert [(c.external_id, c.title) for c in found] == [(DAHL, "Roald Dahl")]


@pytest.mark.parametrize(("asked", "sent"), [(0, 0), (-5, 0), (20, 20)])
async def test_a_book_search_skips_the_offset_it_is_given(
    asked: int, sent: int
) -> None:
    """Open Library takes an offset, so a later window is one request."""
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, fixture("empty_search.json")))

    await provider(http).search("book", "dune", limit=5, offset=asked)

    assert http.requests[0].params["offset"] == sent


async def test_an_author_search_skips_the_offset_it_is_given() -> None:
    """The author search pages the same way."""
    http = InMemoryOutboundHttp()
    http.reply(AUTHOR_SEARCH_URL, served(AUTHOR_SEARCH_URL, {"docs": []}))

    await provider(http).search("author", "dahl", limit=5, offset=10)

    assert http.requests[0].params["offset"] == 10


async def test_a_pasted_author_id_has_nothing_after_the_first_window() -> None:
    """The one author an id names is the whole answer, so a later window is empty."""
    http = InMemoryOutboundHttp()

    assert await provider(http).search("author", DAHL, offset=5) == []
    assert http.requests == []


async def test_an_author_id_that_is_not_there_finds_nothing() -> None:
    """An unknown OL id is an empty result, as for a name nobody has."""
    http = InMemoryOutboundHttp()
    http.reply(author_url("OL9A"), served(author_url("OL9A"), b"", status=404))

    assert await provider(http).search("author", "OL9A") == []


async def test_an_author_is_fetched_with_their_dates_and_life() -> None:
    """An author record keeps Open Library's own names, and the bio's text."""
    http = InMemoryOutboundHttp()
    http.reply(author_url(DAHL), served(author_url(DAHL), fixture("author_full.json")))

    record = await provider(http).fetch("author", DAHL)

    assert (record.external_id, record.kind) == (DAHL, "author")
    assert record.fields["name"] == "Roald Dahl"
    assert record.fields["birth_year"] == 1916
    assert record.fields["death_year"] == 1990
    assert str(record.fields["bio"]).startswith("Roald Dahl was")
    assert record.fields["url"] == f"https://openlibrary.org/authors/{DAHL}"
    assert record.fields["imdb_id"] == "nm0001094"
    assert record.fields["wikidata_id"] == "Q25161"
    assert len(record.fields["alternate_names"]) <= 10


async def test_a_plain_text_bio_is_kept() -> None:
    """Some records give the bio as text rather than an object."""
    http = InMemoryOutboundHttp()
    body = {"type": {"key": "/type/author"}, "name": "A", "bio": "Plain."}
    http.reply(author_url("OL2A"), served(author_url("OL2A"), body))

    assert (await provider(http).fetch("author", "OL2A")).fields["bio"] == "Plain."


@pytest.mark.parametrize("external_id", ["", "OL1M", "OL1", "abc", "OL1A/../x"])
async def test_an_id_that_is_not_an_author_is_never_asked_for(external_id: str) -> None:
    """Only a well-formed author id reaches the address."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).fetch("author", external_id)

    assert http.requests == []


@pytest.mark.parametrize("status", [404, 200])
async def test_a_missing_or_deleted_author_is_not_found(status: int) -> None:
    """A 404, or a record of the delete type, is no author."""
    http = InMemoryOutboundHttp()
    body = {"type": {"key": "/type/delete"}} if status == 200 else {}
    http.reply(author_url("OL3A"), served(author_url("OL3A"), body, status))

    with pytest.raises(NotFoundError):
        await provider(http).fetch("author", "OL3A")


async def test_an_authors_photo_is_fetched_by_their_id_when_there_is_one() -> None:
    """The photo comes back as sent, and a 404 is asked for, not a stand-in."""
    http = InMemoryOutboundHttp()
    http.reply(DAHL_PHOTO, picture(b"photo bytes"))

    image = await provider(http).image(DAHL)

    assert image == ProviderImage(content_type="image/jpeg", data=b"photo bytes")
    assert http.requests[0].params == {"default": "false"}


async def test_an_author_with_no_photo_is_not_found() -> None:
    """Open Library answers 404 when asked for no default picture."""
    http = InMemoryOutboundHttp()
    http.reply(DAHL_PHOTO, picture(b"", status=404))

    with pytest.raises(NotFoundError):
        await provider(http).image(DAHL)


async def test_an_author_with_no_other_database_numbers_gives_none() -> None:
    """A record without `remote_ids` gives empty identifiers, not an error."""
    http = InMemoryOutboundHttp()
    body = {"type": {"key": "/type/author"}, "name": "A", "remote_ids": "odd"}
    http.reply(author_url("OL4A"), served(author_url("OL4A"), body))

    fields = (await provider(http).fetch("author", "OL4A")).fields

    assert (fields["imdb_id"], fields["wikidata_id"]) == (None, None)


async def test_an_author_gives_the_authority_and_music_ids_it_holds() -> None:
    """VIAF, ISNI and MusicBrainz ids let those sources find the same person."""
    body = {
        "type": {"key": "/type/author"},
        "name": "J. K. Rowling",
        "remote_ids": {
            "viaf": "116796842",
            "isni": "000000012148628X",
            "musicbrainz": "569c0d90-28dd-413b-83e4-aaa7c27e667b",
            "wikidata": "Q34660",
        },
    }
    http = SearchesByQuery()
    http.reply(author_url("OL23919A"), served(author_url("OL23919A"), body))
    http.searches["author_key:OL23919A"] = fixture("empty_search.json")

    record = await provider(http).fetch("author", "OL23919A")
    page = await provider(http).record("author", "OL23919A")

    for ids in (record.identifiers, page.record.identifiers):
        assert "viaf:116796842" in ids
        assert "isni:000000012148628X" in ids
        assert "mbartist:569c0d90-28dd-413b-83e4-aaa7c27e667b" in ids
        assert "wikidata:Q34660" in ids


async def test_a_book_and_an_author_each_name_their_own_page_at_open_library() -> None:
    """A result can be opened at Open Library before it is chosen."""
    books = InMemoryOutboundHttp()
    books.reply(SEARCH_URL, served(SEARCH_URL, fixture("search_fox.json")))
    authors = InMemoryOutboundHttp()
    authors.reply(
        AUTHOR_SEARCH_URL, served(AUTHOR_SEARCH_URL, fixture("author_search.json"))
    )

    book = (await provider(books).search("book", "fox"))[0]
    author = (await provider(authors).search("author", "dahl"))[0]

    assert book.url == f"https://openlibrary.org/books/{book.external_id}"
    assert author.url == f"https://openlibrary.org/authors/{DAHL}"


async def test_a_fetched_edition_carries_its_isbn_as_one_identifier() -> None:
    """Its ISBN-10 and ISBN-13 name the same book, so they are one identifier."""
    record = await provider(fox_world()).fetch("book", FOX)

    assert record.identifiers == ("isbn:9780140328721",)


async def test_a_fetched_edition_carries_the_work_it_is_an_edition_of() -> None:
    """A match keeps its work, so another edition of it is known as one you have."""
    http = InMemoryOutboundHttp()
    http.reply(edition_url(FOX), served(edition_url(FOX), fixture("edition_full.json")))
    work = {"docs": [{"key": "/works/OL45804W", "author_name": ["Roald Dahl"]}]}
    http.reply(SEARCH_URL, served(SEARCH_URL, work))

    record = await provider(http).fetch("book", FOX)

    assert record.identifiers == ("isbn:9780140328721", "olwork:OL45804W")
    assert "key" in str(http.requests[-1].params["fields"]).split(",")


async def test_a_fetched_author_carries_the_ids_other_sources_share() -> None:
    """An author's IMDb and Wikidata ids meet the same person at TMDB."""
    http = InMemoryOutboundHttp()
    http.reply(author_url(DAHL), served(author_url(DAHL), fixture("author_full.json")))

    record = await provider(http).fetch("author", DAHL)

    assert record.identifiers == (
        "imdb:nm0001094",
        "olauthor:OL34184A",
        "wikidata:Q25161",
    )


async def test_a_book_found_by_search_carries_its_isbn_as_an_identifier() -> None:
    """So a search result is known as an item matched to the book at any source."""
    doc = {
        "key": "/works/OL893415W",
        "title": "Dune",
        "author_name": ["Frank Herbert"],
        "editions": {
            "docs": [
                {
                    "key": "/books/OL7353617M",
                    "title": "Dune",
                    "isbn": ["0441172717", "9780441172719"],
                }
            ]
        },
    }
    http = InMemoryOutboundHttp()
    http.reply(SEARCH_URL, served(SEARCH_URL, {"docs": [doc]}))

    [found] = await provider(http).search("book", "dune")

    # The work is kept too, to find the other editions you have.
    assert found.identifiers == ("isbn:9780441172719", "olwork:OL893415W")


# A record's page (#1009). Recorded from the live API on 2026-12-03:
# - `record_work.json`: /search.json?q=edition_key:OL7353617M with
#   fields=key,author_name,author_key,subject (subjects cut to five)
# - `record_author_books.json`: /search.json?q=author_key:OL34184A&sort=editions,
#   limit 8, with the search's edition fields (one edition each, trimmed)


class SearchesByQuery(InMemoryOutboundHttp):
    """Open Library answering each `/search.json` question with its own reply."""

    def __init__(self) -> None:
        super().__init__()
        self.searches: dict[str, bytes] = {}

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        max_bytes: int | None = None,
        admin_configured: bool = False,
    ) -> OutboundResponse:
        """Answer a search by its `q`, and anything else as registered."""
        question = str((params or {}).get("q", ""))
        if url == SEARCH_URL and question in self.searches:
            self.requests.append(
                RecordedRequest(
                    url=url,
                    headers=dict(headers or {}),
                    params=dict(params or {}),
                    max_bytes=max_bytes,
                )
            )
            return served(url, self.searches[question])
        return await super().get(
            url,
            headers=headers,
            params=params,
            max_bytes=max_bytes,
            admin_configured=admin_configured,
        )


def fox_page_world() -> SearchesByQuery:
    """Open Library as it answers for the Fantastic Mr. Fox edition's page."""
    http = SearchesByQuery()
    http.reply(edition_url(FOX), served(edition_url(FOX), fixture("edition_full.json")))
    http.searches[f"edition_key:{FOX}"] = fixture("record_work.json")
    http.searches[f"author_key:{DAHL}"] = fixture("record_author_books.json")
    return http


async def test_a_book_s_page_lists_its_author_and_more_by_them() -> None:
    """Written by, then the author's best-known other books, without this one."""
    http = fox_page_world()

    page = await provider(http).record("book", FOX)

    assert page.record.title == "Fantastic Mr. Fox"
    assert page.record.external_id == FOX
    assert page.record.url == f"https://openlibrary.org/books/{FOX}"
    assert "isbn:9780140328721" in page.record.identifiers
    assert "olwork:OL45804W" in page.record.identifiers
    assert [(g.key, g.label, g.kind) for g in page.related] == [
        ("authors", "Written by", "author"),
        ("more_by", "More by Roald Dahl", "book"),
    ]
    [author] = page.related[0].records
    assert (author.title, author.external_id, author.image) == (
        "Roald Dahl",
        DAHL,
        DAHL,
    )
    more = [r.title for r in page.related[1].records]
    assert more[:2] == ["Charlie and the Chocolate Factory", "Matilda"]
    assert not any("Fox" in title for title in more)
    assert [r.params.get("q") for r in http.requests if r.url == SEARCH_URL] == [
        f"edition_key:{FOX}",
        f"author_key:{DAHL}",
    ]


async def test_an_author_s_page_lists_their_books_best_known_first() -> None:
    """An author's biography, then their books by how many editions they have."""
    http = SearchesByQuery()
    http.reply(author_url(DAHL), served(author_url(DAHL), fixture("author_full.json")))
    http.searches[f"author_key:{DAHL}"] = fixture("record_author_books.json")

    page = await provider(http).record("author", DAHL)

    assert page.record.title == "Roald Dahl"
    assert page.summary is not None
    [books] = page.related
    assert (books.key, books.label, books.kind) == ("books", "Books", "book")
    assert books.records[0].title == "Charlie and the Chocolate Factory"
    assert len(books.records) == 8
    assert books.total == 550


async def test_a_book_s_page_for_an_id_that_is_not_an_edition_asks_nothing() -> None:
    """A malformed id is not found before anything is asked."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).record("book", "../OL1M")
    with pytest.raises(NotFoundError):
        await provider(http).record("author", "OL1M")
    assert http.requests == []


async def test_a_refusal_carries_how_long_to_wait() -> None:
    """The wait the source asked for reaches the cache that honours it."""
    http = InMemoryOutboundHttp()
    url = SEARCH_URL
    http.reply(
        url, OutboundResponse(url=url, status=429, headers={"retry-after": "30"})
    )

    with pytest.raises(ProviderUnavailableError) as caught:
        await provider(http).search("book", "dune")

    assert caught.value.retry_after == 30


@pytest.mark.parametrize(
    ("ids", "asked"),
    [
        (("isbn:9780441172719", "olwork:OL893415W"), "isbn:9780441172719"),
        (("imdb:tt0087182", "olwork:OL893415W"), "key:/works/OL893415W"),
    ],
)
async def test_a_book_is_found_by_its_isbn_or_else_its_work(
    ids: tuple[str, ...], asked: str
) -> None:
    """An ISBN names the edition; a work finds one of its editions."""
    http = InMemoryOutboundHttp()
    doc = {
        "key": "/works/OL893415W",
        "title": "Dune",
        "editions": {"docs": [{"key": "/books/OL1M", "title": "Dune"}]},
    }
    http.reply(SEARCH_URL, served(SEARCH_URL, {"docs": [doc]}))

    [found] = await provider(http).find("book", ids)

    assert found.external_id == "OL1M"
    assert http.requests[0].params["q"] == asked


async def test_an_author_is_found_by_their_own_id_alone() -> None:
    """No other database's id is asked of its author search."""
    url = "https://openlibrary.org/authors/OL79034A.json"
    http = InMemoryOutboundHttp()
    http.reply(url, served(url, {"key": "/authors/OL79034A", "name": "Frank Herbert"}))

    [found] = await provider(http).find(
        "author", ("wikidata:Q7934", "olauthor:OL79034A")
    )

    assert (found.title, found.identifiers) == (
        "Frank Herbert",
        ("olauthor:OL79034A",),
    )


@pytest.mark.parametrize(
    ("kind", "ids"),
    [("author", ("imdb:nm0378541",)), ("book", ("imdb:tt0087182", "olauthor:OL1A"))],
)
async def test_ids_open_library_cannot_look_up_ask_nothing(
    kind: str, ids: tuple[str, ...]
) -> None:
    """No request goes out for them."""
    http = InMemoryOutboundHttp()

    assert await provider(http).find(kind, ids) == []
    assert http.requests == []


async def test_an_author_s_books_ask_for_a_hundred() -> None:
    """A prolific author's page lists far more than the short list on a book's page."""
    http = SearchesByQuery()
    http.reply(author_url(DAHL), served(author_url(DAHL), fixture("author_full.json")))
    http.searches[f"author_key:{DAHL}"] = fixture("record_author_books.json")

    await provider(http).record("author", DAHL)

    [asked] = [r for r in http.requests if r.url == SEARCH_URL]
    assert asked.params["limit"] == 100


async def test_an_author_s_books_say_nothing_is_cut_when_all_are_listed() -> None:
    """With the count missing, or no more than shown, there is no total to report."""
    listed = json.loads(fixture("record_author_books.json"))
    del listed["numFound"]
    counts = [listed, {**listed, "numFound": len(listed["docs"])}]
    for body in counts:
        http = SearchesByQuery()
        http.reply(
            author_url(DAHL), served(author_url(DAHL), fixture("author_full.json"))
        )
        http.searches[f"author_key:{DAHL}"] = json.dumps(body).encode()

        page = await provider(http).record("author", DAHL)

        [books] = page.related
        assert books.total is None


LARGE_COVER_URL = "https://covers.openlibrary.org/b/id/9705237-L.jpg"
LARGE_PHOTO_URL = "https://covers.openlibrary.org/a/olid/OL26320A-L.jpg"


async def test_a_cover_to_keep_is_the_large_one() -> None:
    """The large cover comes back as the bytes and type the archive sent."""
    http = InMemoryOutboundHttp()
    http.reply(LARGE_COVER_URL, picture(b"large cover"))

    image = await provider(http).large_image("9705237")

    assert image == ProviderImage(content_type="image/jpeg", data=b"large cover")
    assert [r.url for r in http.requests] == [LARGE_COVER_URL]


async def test_an_author_photo_to_keep_is_the_large_one() -> None:
    """An author's photo is fetched large too, and a missing one is not a picture."""
    http = InMemoryOutboundHttp()
    http.reply(LARGE_PHOTO_URL, picture(b"large photo"))

    image = await provider(http).large_image("OL26320A")

    assert image.data == b"large photo"
    assert [r.url for r in http.requests] == [LARGE_PHOTO_URL]


@pytest.mark.parametrize("ref", ["", "abc", "12.5", "-1", "9705237-L.jpg", "1" * 13])
async def test_no_large_cover_is_asked_for_by_a_reference_that_is_not_a_cover_id(
    ref: str,
) -> None:
    """The same rule as for the medium cover."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).large_image(ref)
    assert http.requests == []


async def test_a_fetched_book_names_its_first_real_cover() -> None:
    """The cover reference is a number, as a search result's is."""
    record = await provider(fox_world()).fetch("book", FOX)

    assert record.image is not None
    assert record.image.isdigit()


async def test_an_author_with_a_photo_names_it_and_one_without_does_not() -> None:
    """The reference is the author's own id, as a search result's is."""
    http = InMemoryOutboundHttp()
    with_photo = {"type": {"key": "/type/author"}, "name": "A", "photos": [-1, 6789]}
    without = {"type": {"key": "/type/author"}, "name": "B"}
    http.reply(author_url("OL2A"), served(author_url("OL2A"), with_photo))
    http.reply(author_url("OL3A"), served(author_url("OL3A"), without))

    assert (await provider(http).fetch("author", "OL2A")).image == "OL2A"
    assert (await provider(http).fetch("author", "OL3A")).image is None
