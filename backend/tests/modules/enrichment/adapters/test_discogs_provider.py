"""The Discogs provider, over recorded responses (no network).

Fixtures in `fixtures/discogs/` were taken from the live API on 2026-12-13 and trimmed
to the fields the provider reads: searches for "kind of blue" (releases and masters)
and "miles davis" (artists), and the records `/releases/2825456`, `/masters/5460` and
`/artists/23755`.
"""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.modules.enrichment.adapters.providers.discogs_provider import DiscogsProvider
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

FIXTURES = Path(__file__).parent / "fixtures" / "discogs"
API = "https://api.discogs.com"
TOKEN = "secret-discogs-token"
PICTURE = "https://i.discogs.com/sig/rs:fit/g:sm/czM6/abc.jpeg"
REF = "sig~rs:fit~g:sm~czM6~abc.jpeg"
JPEG = {"content-type": "image/jpeg"}


def fixture(name: str) -> dict[str, Any]:
    """A recorded response body."""
    body: dict[str, Any] = json.loads(
        (FIXTURES / f"{name}.json").read_text(encoding="utf-8")
    )
    return body


def served(
    url: str,
    body: bytes | dict[str, Any],
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for a dict)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return OutboundResponse(url=url, status=status, body=raw, headers=headers or {})


def world(
    path: str, body: bytes | dict[str, Any], status: int = 200
) -> InMemoryOutboundHttp:
    """Discogs answering one path."""
    http = InMemoryOutboundHttp()
    http.reply(f"{API}{path}", served(f"{API}{path}", body, status))
    return http


def provider(http: InMemoryOutboundHttp, token: str | None = TOKEN) -> DiscogsProvider:
    """The provider over a client that serves recorded replies."""
    return DiscogsProvider(http, token)


def test_it_describes_itself_as_keyed_credited_and_look_only_for_pictures() -> None:
    """Values may be kept, pictures may not, and the credit its terms ask for shows."""
    info = provider(InMemoryOutboundHttp()).info

    assert (info.key, info.label, info.needs_api_key) == ("discogs", "Discogs", True)
    assert [kind.key for kind in info.kinds] == ["release", "master", "artist", "label"]
    assert (info.storage_allowed, info.pictures_saveable) == (True, False)
    assert info.attribution is not None
    assert info.attribution.startswith("Data provided by Discogs.")
    assert "not affiliated with, sponsored or endorsed by Discogs" in info.attribution
    assert info.website == "https://www.discogs.com"
    assert provider(InMemoryOutboundHttp()).has_api_key
    assert not provider(InMemoryOutboundHttp(), None).has_api_key


async def test_it_searches_releases_and_says_which_pressing_each_is() -> None:
    """A result tells pressings apart: year, country, format, label and number."""
    http = world("/database/search", fixture("search_release"))

    found = await provider(http).search("release", "  kind of blue  ")

    first = found[0]
    assert first.title == "Miles Davis - Kind Of Blue"
    assert first.external_id == "2825456"
    assert first.details == (
        "2010 · US · Vinyl, LP, Album, Reissue, Stereo",
        "Columbia · 88697680571",
    )
    assert first.url == "https://www.discogs.com/release/2825456"
    assert first.identifiers == ("discogsrelease:2825456",)
    assert first.image is not None
    assert "/" not in first.image
    request = http.requests[0]
    assert request.headers["Authorization"] == f"Discogs token={TOKEN}"
    assert request.params == {
        "q": "kind of blue",
        "type": "release",
        "per_page": 10,
        "page": 1,
    }


@pytest.mark.parametrize(
    ("kind", "name"), [("master", "search_master"), ("artist", "search_artist")]
)
async def test_it_searches_albums_and_artists(kind: str, name: str) -> None:
    """Each kind asks Discogs for that type."""
    http = world("/database/search", fixture(name))

    found = await provider(http).search(kind, "miles")

    assert found
    assert http.requests[0].params["type"] == kind


async def test_a_barcode_is_searched_as_one_for_releases_only() -> None:
    """Spaces and hyphens in a barcode are left out; an album has none."""
    http = world("/database/search", {"results": []})

    await provider(http).search("release", "8869-7680 5715")
    await provider(http).search("master", "886976805715")

    assert http.requests[0].params["barcode"] == "886976805715"
    assert http.requests[1].params["q"] == "886976805715"


@pytest.mark.parametrize(
    ("limit", "offset", "per_page", "page"),
    [(11, 0, 11, 1), (11, 20, 16, 2), (11, 90, 15, 7), (21, 200, 25, 9)],
)
async def test_a_window_of_a_search_is_one_request(
    limit: int, offset: int, per_page: int, page: int
) -> None:
    """One lookup is counted against the rate, so one request is sent."""
    first = (page - 1) * per_page
    results = [{"id": first + n + 1, "title": "T"} for n in range(per_page)]
    http = world("/database/search", {"results": results})

    found = await provider(http).search("release", "t", limit=limit, offset=offset)

    [request] = http.requests
    assert (request.params["per_page"], request.params["page"]) == (per_page, page)
    assert [c.external_id for c in found] == [str(offset + n + 1) for n in range(limit)]


async def test_entries_that_are_not_records_are_left_out() -> None:
    """A result without a number or a title is skipped, not guessed."""
    http = world(
        "/database/search",
        {"results": ["x", {"id": 0, "title": "a"}, {"id": 3}, {"id": 4, "title": "B"}]},
    )

    found = await provider(http).search("artist", "b")

    assert [(c.external_id, c.details, c.image) for c in found] == [("4", (), None)]


@pytest.mark.parametrize(
    "text",
    [
        "https://www.discogs.com/release/2825456-Miles-Davis-Kind-Of-Blue",
        "discogs.com/de/release/2825456",
        "release/2825456",
        "[r2825456]",
    ],
)
async def test_a_pasted_address_finds_that_one_record(text: str) -> None:
    """The record is read by its number; nothing is searched."""
    http = world("/releases/2825456", fixture("release"))

    found = await provider(http).search("release", text)

    assert [c.title for c in found] == ["Kind Of Blue"]
    assert found[0].details == ("Miles Davis", "2010 · US")
    assert len(http.requests) == 1


async def test_a_number_of_another_kind_or_a_later_window_finds_nothing() -> None:
    """Discogs numbers each kind apart."""
    http = InMemoryOutboundHttp()

    assert await provider(http).search("artist", "release/2825456") == []
    assert await provider(http).search("release", "[r2825456]", offset=10) == []
    assert await provider(http).search("release", "   ") == []
    assert http.requests == []


async def test_a_number_with_no_record_finds_nothing() -> None:
    """A missing record is an empty answer to a search."""
    http = world("/releases/9", {"message": "Release not found."}, 404)

    assert await provider(http).search("release", "release/9") == []


async def test_it_fetches_a_release_with_names_other_music_sources_use() -> None:
    """The fields carry the label, catalogue number, format and tracks."""
    http = world("/releases/2825456", fixture("release"))

    record = await provider(http).fetch("release", "2825456")

    fields = record.fields
    assert fields["title"] == "Kind Of Blue"
    assert fields["artists"] == ["Miles Davis"]
    assert fields["artist"] == "Miles Davis"
    assert fields["release_year"] == 2010
    assert fields["country"] == "US"
    assert fields["labels"] == ["Columbia", "Legacy"]
    assert fields["catalogue_numbers"] == ["88697680571"]
    assert fields["barcode"] == "886976805715"
    assert fields["formats"] == ["Vinyl"]
    assert "180 Gram" in fields["format_details"]
    assert fields["disc_count"] == 1
    assert fields["track_count"] == 5
    assert fields["tracks"][0] == {
        "position": "A1",
        "title": "So What",
        "duration": 536,
    }
    assert fields["url"] == "https://www.discogs.com/release/2825456"
    assert record.identifiers == (
        "barcode:00886976805715",
        "discogsrelease:2825456",
    )
    assert record.image is not None


async def test_a_sparse_release_has_empty_values_not_errors() -> None:
    """Odd or missing values are left empty."""
    http = world(
        "/releases/1",
        {
            "id": 1,
            "title": "T",
            "released": "1959-00-00",
            "year": 0,
            "labels": [{"name": "L (2)", "catno": "none"}],
            "formats": [{"name": "CD", "qty": "?"}],
            "identifiers": [{"type": "Barcode", "value": "no digits"}],
            "artists": [
                {"name": "A (3)", "join": "&"},
                {"name": "B", "anv": "Bee", "join": ","},
                {},
                {"name": "C"},
            ],
            "tracklist": [
                {"type_": "heading", "title": "Side One"},
                {"type_": "track", "title": "Untimed"},
            ],
            "images": [
                {"uri": "https://elsewhere.test/a.jpg"},
                {"uri": "https://i.discogs.com/bad name.jpg"},
            ],
        },
    )

    record = await provider(http).fetch("release", "1")

    fields = record.fields
    assert fields["release_date"] == "1959"
    assert fields["release_year"] is None
    assert fields["labels"] == ["L"]
    assert fields["catalogue_numbers"] == []
    assert fields["barcode"] is None
    assert fields["disc_count"] is None
    assert fields["artist"] == "A & Bee, C"
    assert fields["tracks"] == [{"position": "1", "title": "Untimed"}]
    assert record.image is None


async def test_an_album_says_when_it_first_came_out() -> None:
    """A master release has a first year and no pressing details."""
    http = world("/masters/5460", fixture("master"))

    record = await provider(http).fetch("master", "5460")

    assert record.fields["first_release_year"] == 1959
    assert record.fields["url"] == "https://www.discogs.com/master/5460"
    assert "labels" not in record.fields
    assert record.identifiers == ("discogsmaster:5460",)


async def test_an_artists_profile_loses_discogs_markup() -> None:
    """`[a=Name]` becomes the name and other tags are dropped."""
    body = fixture("artist") | {
        "profile": "Played with [a=Bill Evans] on [b]this[/b] [r123] "
        + "[url=https://example.com]record[/url].\r\nThe end."
    }
    http = world("/artists/23755", body)

    page = await provider(http).record("artist", "23755")

    assert page.summary == "Played with Bill Evans on this  record.\nThe end."
    assert page.record.title == "Miles Davis"
    assert page.record.details == ()
    assert [group.key for group in page.related] == ["groups"]
    assert page.related[0].kind == "artist"


async def test_a_record_page_links_a_releases_artists_and_labels() -> None:
    """Each can be opened or added as a record of its own."""
    http = world("/releases/2825456", fixture("release"))

    page = await provider(http).record("release", "2825456")

    artists, labels = page.related
    assert [(r.external_id, r.title) for r in artists.records] == [
        ("23755", "Miles Davis")
    ]
    assert labels.kind == "label"
    assert [r.title for r in labels.records] == ["Columbia", "Legacy"]
    assert labels.records[0].identifiers == ("discogslabel:1866",)
    assert page.summary is None


async def test_an_albums_page_links_its_artists() -> None:
    """A master release states who made it."""
    http = world("/masters/5460", fixture("master"))

    page = await provider(http).record("master", "5460")

    assert [group.key for group in page.related] == ["artists"]


async def test_a_label_links_what_it_is_part_of_and_what_it_holds() -> None:
    """A parent and sublabels, cut to a page with the count said."""
    body = {
        "id": 5,
        "name": "Columbia (4)",
        "profile": "A label.",
        "urls": ["https://example.com"],
        "parent_label": {"id": 6, "name": "Sony"},
        "sublabels": [{"id": n, "name": f"S{n}"} for n in range(10, 40)]
        + [{"id": 10, "name": "S10"}, {"name": "No number"}],
    }
    http = world("/labels/5", body)

    page = await provider(http).record("label", "5")
    record = await provider(http).fetch("label", "5")

    parent, sublabels = page.related
    assert (parent.label, parent.records[0].title) == ("Part of", "Sony")
    assert (len(sublabels.records), sublabels.total) == (25, 30)
    assert record.fields["parent_label"] == "Sony"
    assert record.fields["homepage"] == "https://example.com"
    assert record.fields["name"] == "Columbia"


async def test_a_record_without_a_title_is_unreadable() -> None:
    """A page cannot be shown of a record with no name."""
    http = world("/releases/1", {"id": 1})

    with pytest.raises(ProviderUnavailableError):
        await provider(http).record("release", "1")
    assert await provider(http).search("release", "release/1") == []


async def test_it_finds_a_record_by_its_number_then_a_release_by_barcode() -> None:
    """Ids another source shares lead to the record without a search by name."""
    own = world("/releases/2825456", fixture("release"))
    by_code = world("/database/search", fixture("search_release"))

    found = await provider(own).find("release", ["discogsrelease:2825456"])
    coded = await provider(by_code).find("release", ["barcode:00886976805715"])

    assert [c.external_id for c in found] == ["2825456"]
    assert len(coded) == 1
    assert by_code.requests[0].params["barcode"] == "886976805715"


@pytest.mark.parametrize(
    ("kind", "known"),
    [
        ("artist", ["barcode:00886976805715"]),
        ("release", ["imdb:tt0133093"]),
        ("release", ["barcode:123456789012345"]),
    ],
)
async def test_it_finds_nothing_without_an_id_it_knows(
    kind: str, known: list[str]
) -> None:
    """Nothing is asked."""
    http = InMemoryOutboundHttp()

    assert await provider(http).find(kind, known) == []
    assert http.requests == []


@pytest.mark.parametrize("external_id", ["0", "abc", "1/2"])
async def test_an_id_that_is_not_a_number_is_not_asked_for(external_id: str) -> None:
    """Only a plain number is put in an address."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).fetch("release", external_id)
    assert http.requests == []


async def test_a_missing_record_is_not_found() -> None:
    """A 404 is said as such."""
    http = world("/artists/9", {}, 404)

    with pytest.raises(NotFoundError):
        await provider(http).record("artist", "9")


async def test_a_kind_it_does_not_search_is_refused() -> None:
    """Films are not Discogs' to search."""
    with pytest.raises(UnknownRecordKindError):
        await provider(InMemoryOutboundHttp()).search("movie", "dune")


async def test_without_a_token_it_asks_nothing() -> None:
    """The source says an administrator must set one."""
    http = InMemoryOutboundHttp()

    with pytest.raises(ProviderUnavailableError) as raised:
        await provider(http, None).search("release", "blue")

    assert raised.value.failure is SourceFailure.KEY_MISSING
    assert http.requests == []


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (401, SourceFailure.KEY_REJECTED),
        (429, SourceFailure.RATE_LIMITED),
        (503, SourceFailure.UNREACHABLE),
    ],
)
async def test_a_refusal_is_recorded_without_the_token_or_the_query(
    status: int, failure: SourceFailure
) -> None:
    """Only the kind of failure is logged."""
    http = world("/database/search", {}, status)

    with capture_logs() as logs, pytest.raises(ProviderUnavailableError) as raised:
        await provider(http).search("release", "private words")

    assert raised.value.failure is failure
    # A refusal that names no wait is left a whole rate window.
    assert raised.value.retry_after == (60 if status == 429 else None)
    assert TOKEN not in str(logs)
    assert "private words" not in str(logs)


async def test_a_timeout_and_an_unreadable_reply_are_unavailable() -> None:
    """Neither leaks as another error."""
    slow = InMemoryOutboundHttp()
    slow.reply(f"{API}/database/search", OutboundHttpError(OutboundFailure.TIMEOUT))
    odd = world("/database/search", b"<html>")

    with pytest.raises(ProviderUnavailableError) as timed_out:
        await provider(slow).search("release", "x")
    with pytest.raises(ProviderUnavailableError) as unreadable:
        await provider(odd).search("release", "x")

    assert timed_out.value.failure is SourceFailure.TIMEOUT
    assert unreadable.value.failure is SourceFailure.UNREADABLE


async def test_a_picture_is_fetched_from_its_signed_path_without_the_token() -> None:
    """It may be kept by a browser for six hours, as long as Discogs allows."""
    http = InMemoryOutboundHttp()
    http.reply(PICTURE, served(PICTURE, b"picture", headers=JPEG))

    small = await provider(http).image(REF)
    large = await provider(http).large_image(REF)

    assert (small.content_type, small.data) == ("image/jpeg", b"picture")
    assert small.max_age == timedelta(hours=6)
    assert large == small
    assert "Authorization" not in http.requests[0].headers


@pytest.mark.parametrize(
    "ref", ["", "a", "..~secret.jpg", "a/b.jpg", "a~b.svg", "a" * 600 + ".jpg"]
)
async def test_only_a_plain_picture_path_is_asked_for(ref: str) -> None:
    """Nothing else is put in an address."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await provider(http).image(ref)
    assert http.requests == []


async def test_a_missing_or_wrong_picture_is_refused() -> None:
    """A 404 is not found; a page served as a picture is unreadable."""
    gone = InMemoryOutboundHttp()
    gone.reply(PICTURE, served(PICTURE, b"", 404))
    wrong = InMemoryOutboundHttp()
    wrong.reply(
        PICTURE, served(PICTURE, b"<html>", headers={"content-type": "text/html"})
    )
    failing = InMemoryOutboundHttp()
    failing.reply(PICTURE, served(PICTURE, b"", 500))

    with pytest.raises(NotFoundError):
        await provider(gone).image(REF)
    with pytest.raises(ProviderUnavailableError):
        await provider(wrong).image(REF)
    with pytest.raises(ProviderUnavailableError):
        await provider(failing).image(REF)


async def test_an_artist_with_no_profile_has_no_biography() -> None:
    """Nothing is made up for what Discogs leaves out."""
    http = world("/artists/1", {"id": 1, "name": "Nobody"})

    record = await provider(http).fetch("artist", "1")

    assert record.fields["biography"] is None
    assert record.fields["homepage"] is None


@pytest.mark.parametrize(("remaining", "wait"), [("0", 60), ("7", None)])
async def test_the_allowance_discogs_reports_is_heeded(
    remaining: str, wait: int | None
) -> None:
    """None left means a rate window of quiet, told once."""
    url = f"{API}/database/search"
    http = InMemoryOutboundHttp()
    headers = {"x-discogs-ratelimit-remaining": remaining}
    http.reply(url, served(url, {"results": []}, headers=headers))
    discogs = provider(http)

    await discogs.search("release", "t")

    assert (discogs.take_wait(), discogs.take_wait()) == (wait, None)
