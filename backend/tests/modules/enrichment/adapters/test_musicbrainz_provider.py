"""The MusicBrainz provider, over recorded responses (no network).

Fixtures in `fixtures/musicbrainz/` were taken from the live API on 2026-12-08 and
trimmed to what the provider reads (MusicBrainz's data is CC0):

- `search_release.json`: a release search for "Abbey Road" by The Beatles
- `search_artist.json`: an artist search for "beatles"
- `search_group.json`: a release group search, shaped like the live reply (the live
  search was busy when the fixtures were taken) from the album's own record
- `release.json`: the 2019 digital release of Abbey Road, with its tracks
- `group.json`: the Abbey Road release group
- `artist.json`: The Beatles, a group; `person.json`: John Lennon, a person
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.modules.enrichment.adapters.providers.musicbrainz_provider import (
    BASE_URL,
    MusicBrainzProvider,
)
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

FIXTURES = Path(__file__).parent / "fixtures" / "musicbrainz"
RELEASE = "cf754b8b-fc50-47b5-b460-a94c61b2fef3"
GROUP = "9162580e-5df4-32de-80cc-f45a8d8a9b1d"
BEATLES = "b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d"
LENNON = "4d5447d7-c61c-4120-ba1b-d7f471d385b9"
COVER = "https://coverartarchive.org"


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES / name).read_bytes())
    return loaded


def _json(url: str, body: object, status: int = 200) -> OutboundResponse:
    return OutboundResponse(url=url, status=status, body=json.dumps(body).encode())


def _http() -> InMemoryOutboundHttp:
    """The service, answering each address with its recorded reply."""
    http = InMemoryOutboundHttp()
    answers = {
        "/release": "search_release.json",
        "/artist": "search_artist.json",
        "/release-group": "search_group.json",
        f"/release/{RELEASE}": "release.json",
        f"/release-group/{GROUP}": "group.json",
        f"/artist/{BEATLES}": "artist.json",
        f"/artist/{LENNON}": "person.json",
    }
    for path, name in answers.items():
        http.reply(f"{BASE_URL}{path}", _json(f"{BASE_URL}{path}", _load(name)))
    return http


def _provider(http: InMemoryOutboundHttp | None = None) -> MusicBrainzProvider:
    return MusicBrainzProvider(http or _http())


def test_it_describes_itself_as_a_key_free_source_whose_pictures_are_not_kept() -> None:
    """Its cover art belongs to its owners, so it is shown and never saved."""
    provider = _provider()

    assert (provider.info.key, provider.info.label) == ("musicbrainz", "MusicBrainz")
    assert [kind.key for kind in provider.info.kinds] == [
        "release",
        "release_group",
        "artist",
    ]
    assert provider.info.needs_api_key is False
    assert provider.has_api_key is False
    assert provider.info.pictures_saveable is False
    assert provider.info.attribution is not None
    assert "CC0" in provider.info.attribution


async def test_a_release_is_searched_by_words_of_its_title_and_artist() -> None:
    """Each word may be in the title or the artist, so either order finds it."""
    http = _http()

    found = await _provider(http).search(
        "release", "abbey road beatles", limit=5, offset=3
    )

    asked = http.requests[0].params
    assert asked["query"] == (
        "(release:abbey OR artist:abbey) AND (release:road OR artist:road) AND "
        + "(release:beatles OR artist:beatles)"
    )
    assert (asked["fmt"], asked["limit"], asked["offset"]) == ("json", 5, 3)
    first = found[0]
    assert first.external_id == RELEASE
    assert first.title == "Abbey Road (remastered)"
    assert first.details[0] == "The Beatles · 2019"
    assert first.details[1] == "UMC"
    assert first.details[2] == "Digital Media · 18 tracks · XW"
    assert first.details[3] == "Barcode 00602567713449"
    assert first.image == f"release:{RELEASE}"
    assert first.url == f"https://musicbrainz.org/release/{RELEASE}"
    assert f"mbrelease:{RELEASE}" in first.identifiers
    assert "barcode:00602567713449" in first.identifiers


async def test_a_search_never_lets_a_persons_words_be_read_as_query_syntax() -> None:
    """Characters Lucene reads as operators are made plain."""
    http = _http()

    await _provider(http).search("artist", 'AC/DC "live" (1) -x')

    assert http.requests[0].params["query"] == (
        r"(artist:AC\/DC OR alias:AC\/DC) AND (artist:\"live\" OR alias:\"live\") AND "
        + r"(artist:\(1\) OR alias:\(1\)) AND (artist:\-x OR alias:\-x)"
    )


@pytest.mark.parametrize(
    "typed",
    ["602567713449", "0602567713449", "0 602567 713449", "00602567713449"],
)
async def test_a_barcode_finds_the_release_however_many_zeros_it_is_written_with(
    typed: str,
) -> None:
    """Every written form it may be stored in is asked for."""
    http = _http()

    await _provider(http).search("release", typed)

    asked = str(http.requests[0].params["query"])
    assert asked.startswith("barcode:")
    assert "barcode:602567713449" in asked
    assert "barcode:00602567713449" in asked


async def test_a_pasted_id_finds_the_one_record_it_names() -> None:
    """No search: the record is read, and a later window has nothing."""
    http = _http()
    provider = _provider(http)

    found = await provider.search("release", RELEASE.upper())
    later = await provider.search("release", RELEASE, offset=10)

    assert [c.external_id for c in found] == [RELEASE]
    assert later == []
    assert http.requests[0].url == f"{BASE_URL}/release/{RELEASE}"
    assert len(http.requests) == 1


async def test_a_pasted_id_that_is_not_there_finds_nothing() -> None:
    """A record that was deleted is no answer, not a failure."""
    other = "00000000-0000-4000-8000-000000000000"
    http = _http()
    http.reply(
        f"{BASE_URL}/artist/{other}",
        _json(f"{BASE_URL}/artist/{other}", {"error": "Not Found"}, status=404),
    )

    assert await _provider(http).search("artist", other) == []


async def test_an_artist_is_searched_by_name_or_alias() -> None:
    """Each word may be the name or one of its aliases."""
    http = _http()

    found = await _provider(http).search("artist", "beatles")

    assert http.requests[0].params["query"] == "(artist:beatles OR alias:beatles)"
    first = found[0]
    assert first.external_id == BEATLES
    assert first.title == "The Beatles"
    assert first.details[0] == "Group · GB · 1960 to 1970"
    assert first.details[1] == "UK rock band, “The Fab Four”"
    assert first.identifiers == (f"mbartist:{BEATLES}",)
    assert first.image is None


async def test_an_album_is_searched_by_its_name_or_its_artist() -> None:
    """A release group is the album itself, whichever edition it was issued as."""
    http = _http()

    found = await _provider(http).search("release_group", "abbey road")

    assert http.requests[0].url == f"{BASE_URL}/release-group"
    assert http.requests[0].params["query"] == (
        "(releasegroup:abbey OR artist:abbey) AND (releasegroup:road OR artist:road)"
    )
    first = found[0]
    assert first.external_id == GROUP
    assert first.details == ("The Beatles · 1969", "Album")
    assert first.image == f"group:{GROUP}"


async def test_a_search_with_no_words_asks_nothing() -> None:
    """Nothing typed, nothing sent."""
    http = _http()

    assert await _provider(http).search("release", "   ") == []
    assert http.requests == []


async def test_a_result_with_no_id_or_name_is_left_out() -> None:
    """One odd entry never fails a whole search."""
    http = _http()
    body = {
        "releases": [
            {"id": "not-an-id", "title": "A"},
            {"id": RELEASE},
            "nonsense",
            {"id": RELEASE, "title": "Abbey Road"},
        ]
    }
    http.reply(f"{BASE_URL}/release", _json(f"{BASE_URL}/release", body))

    found = await _provider(http).search("release", "abbey")

    assert [c.title for c in found] == ["Abbey Road"]


async def test_a_release_is_read_in_one_request_with_its_own_field_names() -> None:
    """Title, artists, date, label, format and the track list, from the one reply."""
    http = _http()

    record = await _provider(http).fetch("release", RELEASE.upper())

    assert len(http.requests) == 1
    asked = http.requests[0]
    assert asked.url == f"{BASE_URL}/release/{RELEASE}"
    assert asked.params["inc"] == (
        "artist-credits+labels+recordings+release-groups+genres+url-rels"
    )
    assert asked.params["fmt"] == "json"
    assert (record.external_id, record.kind) == (RELEASE, "release")
    fields = record.fields
    assert fields["title"] == "Abbey Road"
    assert fields["disambiguation"] == "remastered"
    assert fields["artists"] == ["The Beatles"]
    assert fields["artist"] == "The Beatles"
    assert (fields["release_date"], fields["release_year"]) == ("2019-09-27", 2019)
    assert fields["country"] == "XW"
    assert fields["labels"] == ["UMC"]
    assert fields["catalogue_numbers"] == []
    assert fields["barcode"] == "00602567713449"
    assert fields["formats"] == ["Digital Media"]
    assert (fields["disc_count"], fields["track_count"]) == (1, 18)
    assert (fields["status"], fields["release_type"]) == ("Official", "Album")
    assert fields["language"] == "eng"
    assert fields["url"] == f"https://musicbrainz.org/release/{RELEASE}"


async def test_the_track_list_is_a_row_a_track_with_its_length() -> None:
    """Numbered, titled and timed in seconds, ready for a group or a list field."""
    record = await _provider().fetch("release", RELEASE)

    tracks = record.fields["tracks"]
    assert isinstance(tracks, list)
    assert len(tracks) == 18
    assert tracks[0] == {"position": "1", "title": "Come Together", "duration": 259}
    assert tracks[1] == {"position": "2", "title": "Something", "duration": 182}
    assert record.fields["length"] == "51:19"


async def test_a_release_on_several_discs_numbers_each_track_by_its_disc() -> None:
    """Two discs, so a track says which it is on; one with no length has none."""
    body = _load("release.json")
    disc = body["media"][0]
    body["media"] = [
        {**disc, "tracks": disc["tracks"][:2]},
        {
            "format": "CD",
            "track-count": 1,
            "tracks": [
                {"number": "A1", "position": 1, "title": "Side", "length": None}
            ],
        },
    ]
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{RELEASE}", _json(f"{BASE_URL}/release/{RELEASE}", body)
    )

    record = await _provider(http).fetch("release", RELEASE)

    assert record.fields["tracks"] == [
        {"position": "1-1", "title": "Come Together", "duration": 259},
        {"position": "1-2", "title": "Something", "duration": 182},
        {"position": "2-A1", "title": "Side"},
    ]
    assert record.fields["formats"] == ["Digital Media", "CD"]
    assert record.fields["disc_count"] == 2


async def test_a_long_release_is_cut_to_a_bounded_track_list() -> None:
    """A box set of thousands never fills an item."""
    body = _load("release.json")
    body["media"][0]["tracks"] = [
        {"number": str(n), "position": n, "title": f"T{n}", "length": 60000}
        for n in range(1, 801)
    ]
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{RELEASE}", _json(f"{BASE_URL}/release/{RELEASE}", body)
    )

    record = await _provider(http).fetch("release", RELEASE)

    assert len(record.fields["tracks"]) == 500
    assert record.fields["length"] == "13:20:00"


async def test_a_release_gives_the_ids_other_sources_know_it_by() -> None:
    """Its own id, its album's, and its barcode, which Discogs and shops share."""
    record = await _provider().fetch("release", RELEASE)

    assert record.identifiers == (
        "barcode:00602567713449",
        f"mbgroup:{GROUP}",
        f"mbrelease:{RELEASE}",
    )
    assert record.image == f"release:{RELEASE}"


async def test_a_release_without_a_front_cover_has_no_picture() -> None:
    """The Cover Art Archive says whether there is one."""
    body = _load("release.json")
    body["cover-art-archive"] = {"front": False, "count": 0}
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{RELEASE}", _json(f"{BASE_URL}/release/{RELEASE}", body)
    )

    assert (await _provider(http).fetch("release", RELEASE)).image is None


async def test_labels_and_catalogue_numbers_are_listed_once_each() -> None:
    """A release on one label under two catalogue numbers."""
    body = _load("release.json")
    body["label-info"] = [
        {"label": {"name": "Apple"}, "catalog-number": "PCS 7088"},
        {"label": {"name": "Apple"}, "catalog-number": "PCS 7088"},
        {"label": {"name": "Parlophone"}, "catalog-number": "PCS 7089"},
        {"label": {}},
    ]
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{RELEASE}", _json(f"{BASE_URL}/release/{RELEASE}", body)
    )

    fields = (await _provider(http).fetch("release", RELEASE)).fields

    assert fields["labels"] == ["Apple", "Parlophone"]
    assert fields["catalogue_numbers"] == ["PCS 7088", "PCS 7089"]


async def test_a_release_group_is_the_album_itself() -> None:
    """Its first release date, its type and what it is credited to."""
    record = await _provider().fetch("release_group", GROUP)

    fields = record.fields
    assert fields["title"] == "Abbey Road"
    assert fields["artists"] == ["The Beatles"]
    assert (fields["first_release_date"], fields["first_release_year"]) == (
        "1969-09-26",
        1969,
    )
    assert (fields["release_type"], fields["secondary_types"]) == ("Album", [])
    # The most agreed-on first, ten at most.
    assert fields["genres"] == [
        "rock",
        "pop rock",
        "pop",
        "classic rock",
        "psychedelic",
        "psychedelic rock",
        "ambient",
        "art pop",
        "art rock",
        "dance",
    ]
    assert fields["wikidata_id"] == "Q173643"
    assert record.identifiers == (f"mbgroup:{GROUP}", "wikidata:Q173643")
    # The archive answers for an album with the front of one of its releases.
    assert record.image == f"group:{GROUP}"


async def test_a_band_forms_and_disbands_with_its_countrys_and_aliases() -> None:
    """A group has a formed and a disbanded date, not a birth and a death."""
    record = await _provider().fetch("artist", BEATLES)

    fields = record.fields
    assert (fields["name"], fields["type"], fields["country"]) == (
        "The Beatles",
        "Group",
        "GB",
    )
    assert fields["sort_name"] == "Beatles, The"
    assert (fields["formed"], fields["formed_year"]) == ("1960-03-27", 1960)
    assert (fields["disbanded"], fields["disbanded_year"]) == ("1970-04-10", 1970)
    assert fields["birth_date"] is None
    assert fields["birth_place"] is None
    assert fields["area"] == "United Kingdom"
    assert isinstance(fields["aliases"], list)
    assert "The Beatles" not in fields["aliases"]
    assert fields["website"] == "https://www.thebeatles.com/"
    assert fields["imdb_id"] == "nm1397313"
    assert f"mbartist:{BEATLES}" in record.identifiers
    assert "imdb:nm1397313" in record.identifiers


async def test_a_person_is_born_and_dies_with_the_ids_other_sources_share() -> None:
    """The IMDb and Wikidata ids let a film database find the same person."""
    record = await _provider().fetch("artist", LENNON)

    fields = record.fields
    assert (fields["birth_date"], fields["birth_year"]) == ("1940-10-09", 1940)
    assert (fields["death_date"], fields["death_year"]) == ("1980-12-08", 1980)
    assert fields["birth_place"] == {"label": "Liverpool"}
    assert fields["gender"] == "Male"
    assert fields["formed"] is None
    assert fields["wikidata_id"] == "Q1203"
    assert record.identifiers == (
        "imdb:nm0006168",
        f"mbartist:{LENNON}",
        "wikidata:Q1203",
    )


async def test_a_record_page_lists_the_artists_a_release_is_credited_to() -> None:
    """One request gives the record and its artists, so nothing more is asked."""
    http = _http()

    page = await _provider(http).record("release", RELEASE)

    assert len(http.requests) == 1
    assert page.record.title == "Abbey Road (remastered)"
    assert page.record.image == f"release:{RELEASE}"
    assert page.summary == "Album · Official"
    group = page.related[0]
    assert (group.key, group.label, group.kind) == ("artists", "By", "artist")
    assert [artist.title for artist in group.records] == ["The Beatles"]
    assert group.records[0].external_id == BEATLES


async def test_a_release_names_the_album_it_is_an_edition_of() -> None:
    """The release group is the album, which the person may own as another edition."""
    page = await _provider().record("release", RELEASE)

    album = page.related[1]
    assert (album.key, album.label, album.kind) == ("album", "Album", "release_group")
    assert [record.external_id for record in album.records] == [GROUP]


def _artist_page(body: dict[str, Any], artist_id: str) -> MusicBrainzProvider:
    http = _http()
    url = f"{BASE_URL}/artist/{artist_id}"
    http.reply(url, _json(url, body))
    return _provider(http)


def _member(direction: str, name: str, mbid: str) -> dict[str, Any]:
    return {
        "type": "member of band",
        "direction": direction,
        "artist": {"id": mbid, "name": name, "type": "Person"},
    }


async def test_a_bands_page_lists_its_members_and_its_albums_newest_first() -> None:
    """MusicBrainz states a band's members and albums: both are facts, not guesses."""
    pete = "11111111-1111-4111-8111-111111111111"
    albums = [
        {
            "id": "22222222-2222-4222-8222-222222222222",
            "title": "Old",
            "first-release-date": "1963",
        },
        {
            "id": "33333333-3333-4333-8333-333333333333",
            "title": "New",
            "first-release-date": "1970-05",
        },
        {"id": "44444444-4444-4444-8444-444444444444", "title": "Undated"},
    ]
    body = {
        **_load("artist.json"),
        "relations": [
            _member("backward", "Pete Best", pete),
            _member("backward", "Pete Best", pete),
            {"type": "official homepage", "url": {"resource": "https://example.test"}},
            _member(
                "forward", "Some Other Band", "55555555-5555-4555-8555-555555555555"
            ),
        ],
        "release-groups": albums,
    }

    page = await _artist_page(body, BEATLES).record("artist", BEATLES)

    members, member_of, album_group = page.related
    assert (members.label, members.kind) == ("Members", "artist")
    assert [record.title for record in members.records] == ["Pete Best"]
    assert [record.title for record in member_of.records] == ["Some Other Band"]
    assert (album_group.label, album_group.kind) == ("Albums", "release_group")
    assert [record.title for record in album_group.records] == ["New", "Old", "Undated"]


async def test_a_person_lists_the_bands_they_belong_to_and_no_empty_group() -> None:
    """A group with nothing in it is left out, rather than shown empty."""
    body = {
        **_load("person.json"),
        "relations": [_member("forward", "The Beatles", BEATLES)],
        "release-groups": [],
    }

    page = await _artist_page(body, LENNON).record("artist", LENNON)

    [bands] = page.related
    assert (bands.key, bands.label) == ("member-of", "Member of")
    assert bands.records[0].external_id == BEATLES


async def test_a_long_discography_is_cut_to_the_newest() -> None:
    """A prolific artist's page keeps to the newest albums."""
    body = {
        **_load("artist.json"),
        "relations": [],
        "release-groups": [
            {
                "id": f"00000000-0000-4000-8000-{number:012d}",
                "title": f"Album {number}",
                "first-release-date": f"{1900 + number}",
            }
            for number in range(1, 31)
        ],
    }

    page = await _artist_page(body, BEATLES).record("artist", BEATLES)

    [albums] = page.related
    assert len(albums.records) == 25
    assert albums.records[0].title == "Album 30"


async def test_an_albums_page_lists_its_releases_newest_first() -> None:
    """The editions of an album, as MusicBrainz lists them, with the latest first."""
    url = f"{BASE_URL}/release-group/{GROUP}"
    http = _http()
    http.reply(
        url,
        _json(
            url,
            {
                **_load("group.json"),
                "releases": [
                    {
                        "id": "66666666-6666-4666-8666-666666666666",
                        "title": "LP",
                        "date": "1969",
                    },
                    {
                        "id": "77777777-7777-4777-8777-777777777777",
                        "title": "CD",
                        "date": "1987",
                    },
                ],
            },
        ),
    )

    page = await _provider(http).record("release_group", GROUP)

    releases = next(group for group in page.related if group.key == "releases")
    assert (releases.label, releases.kind) == ("Releases", "release")
    assert [record.title for record in releases.records] == ["CD", "LP"]


async def test_an_artists_page_with_no_relations_lists_nothing_related() -> None:
    """A fixture with no stated members or albums gives no groups."""
    body = {**_load("artist.json"), "relations": [], "release-groups": []}

    page = await _artist_page(body, BEATLES).record("artist", BEATLES)

    assert page.related == ()
    assert page.summary is not None
    assert page.summary.startswith("Group · United Kingdom")
    assert page.summary is not None
    assert page.summary.startswith("Group · United Kingdom")


async def test_a_record_is_found_again_by_its_own_id_or_by_barcode() -> None:
    """The ids a record gave are how it is found at this source later."""
    http = _http()
    provider = _provider(http)

    by_id = await provider.find("release", [f"mbrelease:{RELEASE}"])
    by_barcode = await provider.find("release", ["barcode:00602567713449"])
    artist = await provider.find("artist", [f"mbartist:{BEATLES}"])
    nothing = await provider.find("release_group", ["imdb:nm0006168"])

    assert [c.external_id for c in by_id] == [RELEASE]
    assert by_barcode[0].external_id == RELEASE
    assert [c.external_id for c in artist] == [BEATLES]
    assert nothing == []
    # The barcode is looked up as typed, a release at a time.
    assert http.requests[1].params["limit"] == 1
    assert "barcode:602567713449" in str(http.requests[1].params["query"])
    # Nothing is asked when no id is one this source reads.
    assert len(http.requests) == 3


async def test_an_id_that_is_not_one_is_no_such_record() -> None:
    """Nothing is sent for an id that could not name a record."""
    http = _http()

    with pytest.raises(NotFoundError, match="no release"):
        await _provider(http).fetch("release", "../../etc")
    assert http.requests == []


async def test_a_record_that_is_gone_is_not_found() -> None:
    """A 404 is the source saying there is no such record."""
    other = "00000000-0000-4000-8000-000000000000"
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{other}",
        _json(f"{BASE_URL}/release/{other}", {"error": "Not Found"}, status=404),
    )

    with pytest.raises(NotFoundError, match="no release"):
        await _provider(http).fetch("release", other)


@pytest.mark.parametrize("call", ["search", "fetch", "record", "find"])
async def test_a_kind_it_does_not_search_is_refused(call: str) -> None:
    """Only releases, albums and artists."""
    provider = _provider()
    args: dict[str, tuple[Any, ...]] = {
        "search": ("movie", "x"),
        "fetch": ("movie", RELEASE),
        "record": ("movie", RELEASE),
        "find": ("movie", []),
    }

    with pytest.raises(UnknownRecordKindError):
        await getattr(provider, call)(*args[call])


class _BusyOnce(InMemoryOutboundHttp):
    """Answers busy a number of times, then as recorded."""

    def __init__(self, busy: int, retry_after: str = "1") -> None:
        super().__init__()
        self.busy = busy
        self.retry_after = retry_after

    async def get(self, url: str, **kwargs: Any) -> OutboundResponse:  # noqa: ANN401
        """Refuse the first requests, as MusicBrainz does when it is busy."""
        if self.busy <= 0 or not url.endswith("/release"):
            return await super().get(url, **kwargs)
        self.busy -= 1
        recorded = self._replies.get(url)
        self.reply(
            url,
            OutboundResponse(
                url=url,
                status=503,
                headers={"retry-after": self.retry_after},
                body=b'{"error": "busy"}',
            ),
        )
        try:
            return await super().get(url, **kwargs)
        finally:
            if recorded is not None:
                self.reply(url, recorded)


async def test_a_short_busy_answer_is_waited_out_and_asked_again_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MusicBrainz says busy for a second; the lookup goes ahead after it."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    http = _BusyOnce(1)
    http.reply(
        f"{BASE_URL}/release",
        _json(f"{BASE_URL}/release", _load("search_release.json")),
    )

    found = await _provider(http).search("release", "abbey")

    assert found
    assert slept == [1]
    assert len(http.requests) == 2


async def test_a_busy_answer_twice_in_a_row_is_told_not_asked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One more try is all the source is asked, however many times it says busy."""

    async def fake_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    http = _BusyOnce(5)

    with pytest.raises(ProviderUnavailableError) as raised:
        await _provider(http).search("release", "abbey")

    assert raised.value.retry_after == 1
    assert len(http.requests) == 2


async def test_a_long_retry_after_is_not_slept_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source asking for quiet is left alone, and the caller told."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    http = _BusyOnce(5, retry_after="30")

    with pytest.raises(ProviderUnavailableError) as raised:
        await _provider(http).search("release", "abbey")

    assert raised.value.retry_after == 30
    assert slept == []
    assert len(http.requests) == 1


async def test_a_busy_source_is_told_with_when_to_try_again() -> None:
    """MusicBrainz answers 503 with a Retry-After when it is asked too fast."""
    http = _http()
    http.reply(
        f"{BASE_URL}/release",
        OutboundResponse(
            url=f"{BASE_URL}/release",
            status=503,
            headers={"retry-after": "2"},
            body=b'{"error": "busy"}',
        ),
    )

    with pytest.raises(ProviderUnavailableError) as raised:
        await _provider(http).search("release", "abbey")

    assert "could not be reached" in str(raised.value)
    assert raised.value.retry_after == 2


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (OutboundFailure.TIMEOUT, SourceFailure.TIMEOUT),
        (OutboundFailure.NETWORK, SourceFailure.UNREACHABLE),
    ],
)
async def test_a_request_that_fails_is_unavailable_with_why(
    failure: OutboundFailure, expected: SourceFailure
) -> None:
    """The kind of failure is kept for the Status page."""
    http = _http()
    http.reply(f"{BASE_URL}/release", OutboundHttpError(failure))

    with pytest.raises(ProviderUnavailableError) as raised:
        await _provider(http).search("release", "abbey")

    assert raised.value.failure is expected


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]"])
async def test_a_reply_that_cannot_be_read_is_unavailable_not_a_crash(
    body: bytes,
) -> None:
    """Outside data of the wrong shape says so."""
    http = _http()
    http.reply(
        f"{BASE_URL}/release",
        OutboundResponse(url=f"{BASE_URL}/release", status=200, body=body),
    )

    with pytest.raises(ProviderUnavailableError, match="could not read"):
        await _provider(http).search("release", "abbey")


async def test_a_record_with_no_id_in_its_reply_is_unreadable() -> None:
    """The reply is not the record asked for."""
    http = _http()
    http.reply(
        f"{BASE_URL}/release/{RELEASE}",
        _json(f"{BASE_URL}/release/{RELEASE}", {"title": "Abbey Road"}),
    )

    with pytest.raises(ProviderUnavailableError, match="could not read"):
        await _provider(http).fetch("release", RELEASE)


async def test_a_reply_from_another_host_is_refused() -> None:
    """A redirect to somewhere else is never believed."""
    http = _http()
    http.reply(
        f"{BASE_URL}/release",
        OutboundResponse(url="https://evil.example/release", status=200, body=b"{}"),
    )

    with pytest.raises(ProviderUnavailableError):
        await _provider(http).search("release", "abbey")


async def test_a_cover_is_read_from_the_cover_art_archive_at_two_sizes() -> None:
    """The small one for a result, the large one for a person who wants it."""
    http = _http()
    for size, data in (("250", b"small"), ("1200", b"large")):
        url = f"{COVER}/release/{RELEASE}/front-{size}"
        http.reply(
            url,
            OutboundResponse(
                url="https://archive.org/download/x.jpg",
                status=200,
                headers={"content-type": "image/jpeg"},
                body=data,
            ),
        )
    provider = _provider(http)

    small = await provider.image(f"release:{RELEASE}")
    large = await provider.large_image(f"release:{RELEASE}")

    assert (small.content_type, small.data) == ("image/jpeg", b"small")
    assert large.data == b"large"
    assert http.requests[1].max_bytes > http.requests[0].max_bytes  # type: ignore[operator]


async def test_an_album_cover_is_asked_for_by_its_release_group() -> None:
    """The reference says which kind of record the picture is of."""
    http = _http()
    url = f"{COVER}/release-group/{GROUP}/front-250"
    http.reply(
        url,
        OutboundResponse(
            url=url, status=200, headers={"content-type": "image/png"}, body=b"x"
        ),
    )

    assert (await _provider(http).image(f"group:{GROUP}")).content_type == "image/png"


@pytest.mark.parametrize(
    "ref", ["", "release:../x", f"artist:{BEATLES}", RELEASE, f"release:{RELEASE}/x"]
)
async def test_a_reference_that_is_not_a_cover_asks_nothing(ref: str) -> None:
    """Only what the source gave is ever put in an address."""
    http = _http()

    with pytest.raises(NotFoundError):
        await _provider(http).image(ref)
    assert http.requests == []


async def test_a_release_with_no_cover_is_not_found() -> None:
    """A 404 from the archive is no cover, not a failure."""
    http = _http()
    url = f"{COVER}/release/{RELEASE}/front-250"
    http.reply(url, OutboundResponse(url=url, status=404))

    with pytest.raises(NotFoundError, match="no such cover"):
        await _provider(http).image(f"release:{RELEASE}")


async def test_a_cover_that_is_not_a_picture_is_refused() -> None:
    """A page of script is never passed on as an image."""
    http = _http()
    url = f"{COVER}/release/{RELEASE}/front-250"
    http.reply(
        url,
        OutboundResponse(
            url=url,
            status=200,
            headers={"content-type": "image/svg+xml"},
            body=b"<svg/>",
        ),
    )

    with pytest.raises(ProviderUnavailableError, match="could not read"):
        await _provider(http).image(f"release:{RELEASE}")


async def test_a_cover_that_cannot_be_fetched_is_unavailable() -> None:
    """The archive being down says so."""
    http = _http()
    http.reply(
        f"{COVER}/release/{RELEASE}/front-250",
        OutboundHttpError(OutboundFailure.NETWORK),
    )

    with pytest.raises(ProviderUnavailableError):
        await _provider(http).image(f"release:{RELEASE}")


async def test_a_note_that_is_bracketed_already_is_not_bracketed_again() -> None:
    """MusicBrainz writes some as "(Super Deluxe Edition)", and some without."""
    body = _load("search_release.json")
    body["releases"][0]["disambiguation"] = "(Super Deluxe Edition)"
    body["releases"][1]["disambiguation"] = "remastered"
    http = _http()
    http.reply(f"{BASE_URL}/release", _json(f"{BASE_URL}/release", body))

    found = await _provider(http).search("release", "abbey")

    assert found[0].title == "Abbey Road (Super Deluxe Edition)"
    assert found[1].title.endswith(" (remastered)")


def _address_http(reply: object, status: int = 200) -> InMemoryOutboundHttp:
    http = _http()
    http.reply(f"{BASE_URL}/url", _json(f"{BASE_URL}/url", reply, status))
    return http


ARNIE = "221baa3f-7f79-4047-9a14-a6b49eacf6c0"
_ARTIST_AT_ADDRESS = {
    "relations": [
        {
            "type": "IMDb",
            "target-type": "artist",
            "artist": {"id": ARNIE, "name": "Arnold Schwarzenegger", "type": "Person"},
        }
    ]
}


async def test_an_artist_is_found_by_the_imdb_id_another_source_gives_it() -> None:
    """A film database's person meets the artist MusicBrainz links to that IMDb page."""
    http = _address_http(_ARTIST_AT_ADDRESS)

    found = await _provider(http).find("artist", ["imdb:nm0000216"])

    assert [c.external_id for c in found] == [ARNIE]
    [request] = http.requests
    assert request.params["resource"] == "https://www.imdb.com/name/nm0000216/"


async def test_an_artist_is_found_by_a_wikidata_id() -> None:
    """The same artist is met at the Wikidata page MusicBrainz links to."""
    http = _address_http(_ARTIST_AT_ADDRESS)

    found = await _provider(http).find("artist", ["wikidata:Q2685"])

    assert [c.title for c in found] == ["Arnold Schwarzenegger"]
    assert http.requests[0].params["resource"] == "https://www.wikidata.org/wiki/Q2685"


async def test_an_address_musicbrainz_does_not_hold_finds_nothing() -> None:
    """An id MusicBrainz has no page for is no match, not an error."""
    http = _address_http({"error": "Not Found"}, status=404)

    assert await _provider(http).find("artist", ["imdb:nm0000216"]) == []


async def test_the_next_address_is_tried_when_the_first_finds_nothing() -> None:
    """Each id the item has is tried until one finds the artist."""
    http = _address_http({"relations": []})

    assert await _provider(http).find("artist", ["wikidata:Q1", "imdb:nm0000216"]) == []
    assert len(http.requests) == 2


async def test_an_id_that_names_no_address_asks_nothing() -> None:
    """A film's id, or a release (no page at those sites), is not looked up."""
    http = _address_http(_ARTIST_AT_ADDRESS)

    assert await _provider(http).find("artist", ["imdb:tt0088763"]) == []
    assert await _provider(http).find("release", ["imdb:nm0000216"]) == []
    assert http.requests == []


def _link(kind: str, address: str) -> dict[str, Any]:
    return {"type": kind, "url": {"resource": address}}


async def test_an_artist_gives_the_ids_of_the_databases_it_links_to() -> None:
    """Discogs, VIAF and ISNI ids let those sources find the same artist."""
    body = {
        **_load("artist.json"),
        "isnis": ["0000 0001 2170 7484"],
        "relations": [
            _link("discogs", "https://www.discogs.com/artist/82730"),
            _link("VIAF", "https://viaf.org/viaf/109557338"),
        ],
    }

    record = await _artist_page(body, BEATLES).fetch("artist", BEATLES)

    assert "discogsartist:82730" in record.identifiers
    assert "viaf:109557338" in record.identifiers
    assert "isni:0000000121707484" in record.identifiers


async def test_an_album_and_a_release_give_their_discogs_ids() -> None:
    """A release group is Discogs' master; a release is its release."""
    group_url = f"{BASE_URL}/release-group/{GROUP}"
    release_url = f"{BASE_URL}/release/{RELEASE}"
    http = _http()
    http.reply(
        group_url,
        _json(
            group_url,
            {
                **_load("group.json"),
                "relations": [_link("discogs", "https://www.discogs.com/master/24047")],
            },
        ),
    )
    http.reply(
        release_url,
        _json(
            release_url,
            {
                **_load("release.json"),
                "relations": [_link("discogs", "https://www.discogs.com/release/9999")],
            },
        ),
    )
    provider = _provider(http)

    group = await provider.fetch("release_group", GROUP)
    release = await provider.fetch("release", RELEASE)

    assert "discogsmaster:24047" in group.identifiers
    assert "discogsrelease:9999" in release.identifiers


async def test_a_record_is_found_by_the_discogs_or_viaf_page_it_links_to() -> None:
    """The other databases' ids are looked up as the pages MusicBrainz holds."""
    http = _address_http(_ARTIST_AT_ADDRESS)
    provider = _provider(http)

    await provider.find("artist", ["viaf:109557338"])
    await provider.find("artist", ["discogsartist:82730"])
    await provider.find("release_group", ["discogsmaster:24047"])

    asked = [request.params["resource"] for request in http.requests]
    assert asked == [
        "https://viaf.org/viaf/109557338",
        "https://www.discogs.com/artist/82730",
        "https://www.discogs.com/master/24047",
    ]
