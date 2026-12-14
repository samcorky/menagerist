"""TVmaze as a source: what it asks for, and what it reads from recorded replies."""

import json
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.modules.enrichment.adapters.providers.tvmaze_provider import TvmazeProvider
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

FIXTURES = Path(__file__).parent / "fixtures" / "tvmaze"
API = "https://api.tvmaze.com"
PICTURE = "https://static.tvmaze.com/uploads/images"
SHOW = f"{API}/shows/210"
PERSON = f"{API}/people/34550"


def fixture(name: str) -> Any:  # noqa: ANN401
    """A recorded response body."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def served(url: str, body: object, status: int = 200) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for anything else)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return OutboundResponse(
        url=url, status=status, body=raw, headers={"content-type": "image/jpeg"}
    )


def world(url: str, body: object, status: int = 200) -> InMemoryOutboundHttp:
    """TVmaze answering one address."""
    http = InMemoryOutboundHttp()
    http.reply(url, served(url, body, status))
    return http


def test_it_describes_itself_as_keyless_and_credited() -> None:
    """Values and pictures may be kept, with the credit its licence asks for."""
    provider = TvmazeProvider(InMemoryOutboundHttp())
    info = provider.info

    assert (info.key, info.needs_api_key, provider.has_api_key) == (
        "tvmaze",
        False,
        False,
    )
    kinds = [kind.key for kind in info.kinds]
    assert kinds == ["tv", "season", "episode", "person"]
    assert (info.storage_allowed, info.pictures_saveable) == (True, True)
    assert info.attribution is not None
    assert "CC BY-SA" in info.attribution


async def test_a_series_search_shows_enough_to_tell_them_apart() -> None:
    """The year, where it is shown and the start of the summary."""
    http = world(f"{API}/search/shows", fixture("search_shows"))

    found = await TvmazeProvider(http).search("tv", "doctor who")

    assert http.requests[0].params == {"q": "doctor who"}
    first = found[0]
    assert (first.external_id, first.title, first.image) == (
        "210",
        "Doctor Who",
        "488~1220400.jpg",
    )
    assert first.details[0] == "2005 · BBC One"
    assert first.details[1].startswith("Adventures across time")
    assert first.url == "https://www.tvmaze.com/shows/210"
    assert first.identifiers == ("tvmazetv:210",)
    assert len(found) == 3


async def test_a_later_window_is_taken_from_the_one_answer() -> None:
    """TVmaze has no pages: the best ten are all there is."""
    http = world(f"{API}/search/shows", fixture("search_shows"))

    found = await TvmazeProvider(http).search("tv", "doctor who", limit=2, offset=2)

    assert [c.external_id for c in found] == ["766"]
    assert len(http.requests) == 1


async def test_people_are_searched_apart() -> None:
    """A person with nothing more than a name still shows."""
    http = world(f"{API}/search/people", fixture("search_people"))

    found = await TvmazeProvider(http).search("person", "tennant")

    assert (found[0].title, found[0].details, found[0].image) == (
        "Will Tennant",
        (),
        None,
    )


@pytest.mark.parametrize(
    "text", ["https://www.tvmaze.com/shows/210/doctor-who", "tvmaze:210", "shows/210"]
)
async def test_a_pasted_address_or_number_finds_that_record(text: str) -> None:
    """One request for the record itself."""
    http = world(f"{API}/shows/210", fixture("show"))

    found = await TvmazeProvider(http).search("tv", text)

    assert [c.external_id for c in found] == ["210"]
    assert len(http.requests) == 1


async def test_a_number_for_another_kind_or_page_or_nothing_finds_nothing() -> None:
    """Nothing is asked."""
    http = InMemoryOutboundHttp()
    provider = TvmazeProvider(http)

    assert await provider.search("tv", "people/34550") == []
    assert await provider.search("tv", "tvmaze:210", offset=10) == []
    assert await provider.search("tv", "  ") == []
    assert http.requests == []


async def test_a_number_with_no_record_finds_nothing() -> None:
    """A missing record is an empty answer to a search."""
    http = world(f"{API}/shows/9", {"status": 404}, 404)

    assert await TvmazeProvider(http).search("tv", "tvmaze:9") == []


@pytest.mark.parametrize(
    ("identifiers", "url", "params"),
    [
        (["tvmazetv:210", "imdb:tt0436992"], f"{API}/shows/210", {}),
        (["imdb:tt0436992"], f"{API}/lookup/shows", {"imdb": "tt0436992"}),
        (["tvdbtv:78804"], f"{API}/lookup/shows", {"thetvdb": "78804"}),
    ],
)
async def test_a_series_is_found_by_one_shared_number(
    identifiers: list[str], url: str, params: dict[str, str]
) -> None:
    """Its own number first, then IMDb's, then TheTVDB's."""
    http = world(url, fixture("show"))

    found = await TvmazeProvider(http).find("tv", identifiers)

    assert [c.external_id for c in found] == ["210"]
    assert [dict(request.params or {}) for request in http.requests] == [params]


async def test_a_number_nobody_knows_finds_nothing() -> None:
    """Missing, unnamed, or a kind TVmaze cannot be asked about that way."""
    missing = world(f"{API}/lookup/shows", {}, 404)
    unnamed = world(f"{API}/lookup/shows", {})
    silent = InMemoryOutboundHttp()

    assert await TvmazeProvider(missing).find("tv", ["imdb:tt0436992"]) == []
    assert await TvmazeProvider(unnamed).find("tv", ["imdb:tt0436992"]) == []
    assert await TvmazeProvider(silent).find("tv", ["isbn:9780000000002"]) == []
    assert await TvmazeProvider(silent).find("person", ["imdb:nm0000001"]) == []
    assert silent.requests == []


async def test_a_series_is_fetched_with_the_names_other_tv_sources_use() -> None:
    """One request brings the seasons, cast and crew."""
    http = world(SHOW, fixture("show"))

    record = await TvmazeProvider(http).fetch("tv", "210")

    assert http.requests[0].params == {
        "embed[0]": "seasons",
        "embed[1]": "cast",
        "embed[2]": "crew",
    }
    fields = record.fields
    assert fields["name"] == "Doctor Who"
    assert fields["overview"].startswith("Adventures across time and space")
    assert fields["overview"].endswith("alien and companions.")
    assert (fields["first_air_date"], fields["first_air_year"]) == ("2005-03-26", 2005)
    assert fields["number_of_seasons"] == 2
    assert fields["creators"] == ["Sydney Newman", "Verity Lambert"]
    assert fields["cast"] == ["Matt Smith", "David Tennant", "Karen Gillan"]
    assert (fields["networks"], fields["origin_country"]) == (
        ["BBC One"],
        ["United Kingdom"],
    )
    assert record.identifiers == ("imdb:tt0436992", "tvdbtv:78804", "tvmazetv:210")
    assert record.image == "488~1220400.jpg"


async def test_a_bare_series_has_empty_fields() -> None:
    """A streaming service stands in for a network; anything missing is empty."""
    body = {
        "id": 210,
        "name": "Quiet",
        "webChannel": {"name": "Online"},
        "genres": None,
        "summary": "<p>One &amp; two</p><p>Three</p>",
        "image": {"medium": "https://elsewhere.example/1.jpg"},
    }

    record = await TvmazeProvider(world(SHOW, body)).fetch("tv", "210")

    fields = record.fields
    assert fields["networks"] == ["Online"]
    assert (fields["genres"], fields["cast"], fields["origin_country"]) == ([], [], [])
    assert fields["number_of_seasons"] is None
    assert fields["overview"] == "One & two\nThree"
    assert record.image is None


async def test_a_person_is_fetched_with_what_they_are_known_for() -> None:
    """Their parts come in the same request."""
    http = world(PERSON, fixture("person"))

    record = await TvmazeProvider(http).fetch("person", "34550")

    assert record.fields["name"] == "Matt Smith"
    assert record.fields["birthday"] == "1982-10-28"
    assert record.fields["known_for"] == ["Doctor Who", "The Crown", "Moses Jones"]
    assert record.identifiers == ("tvmazeperson:34550",)


async def test_a_series_page_links_its_creators_and_cast() -> None:
    """Each cast member keeps the part played."""
    page = await TvmazeProvider(world(SHOW, fixture("show"))).record("tv", "210")

    creators, cast, seasons = page.related
    assert [c.external_id for c in seasons.records] == ["210-1", "210-2"]
    assert [c.title for c in creators.records] == ["Sydney Newman", "Verity Lambert"]
    assert (cast.records[0].title, cast.records[0].link_detail) == (
        "Matt Smith",
        "The Eleventh Doctor",
    )
    assert page.summary is not None
    assert page.record.identifiers[0] == "imdb:tt0436992"
    assert page.record.details == ("2005 · BBC One",)


async def test_a_person_page_links_the_series_they_acted_in() -> None:
    """The series are named from the links, with no further request."""
    http = world(PERSON, fixture("person"))

    page = await TvmazeProvider(http).record("person", "34550")

    [roles] = page.related
    assert [(c.external_id, c.title) for c in roles.records] == [
        ("210", "Doctor Who"),
        ("3594", "The Crown"),
        ("7697", "Moses Jones"),
    ]
    assert roles.records[0].link_detail == "The Eleventh Doctor"
    assert len(http.requests) == 1


async def test_links_that_name_nothing_are_left_out() -> None:
    """A role with no series, and a cast entry with no person."""
    body = {"id": 34550, "name": "A", "_embedded": {"castcredits": [{}]}}

    page = await TvmazeProvider(world(PERSON, body)).record("person", "34550")

    assert page.related == ()


@pytest.mark.parametrize("number", ["0", "abc", "9999999999"])
async def test_something_that_is_not_a_number_is_not_asked_for(number: str) -> None:
    """Only a plain record number reaches the address."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await TvmazeProvider(http).fetch("tv", number)

    assert http.requests == []


async def test_a_missing_or_nameless_record_is_an_error() -> None:
    """Not found is told apart from unreadable."""
    missing = world(SHOW, {}, 404)
    nameless = world(SHOW, {"id": 210})

    with pytest.raises(NotFoundError):
        await TvmazeProvider(missing).record("tv", "210")
    with pytest.raises(ProviderUnavailableError):
        await TvmazeProvider(nameless).record("tv", "210")


async def test_a_picture_is_read_at_the_size_wanted() -> None:
    """Small for a list, as uploaded for keeping."""
    small = f"{PICTURE}/medium_portrait/488/1220400.jpg"
    large = f"{PICTURE}/original_untouched/488/1220400.jpg"
    http = world(small, b"small")
    http.reply(large, served(large, b"large"))
    provider = TvmazeProvider(http)

    assert (await provider.image("488~1220400.jpg")).data == b"small"
    assert (await provider.large_image("488~1220400.jpg")).data == b"large"


async def test_a_picture_that_cannot_be_read_is_told() -> None:
    """A strange reference, a missing file, a failure and a page that is not one."""
    url = f"{PICTURE}/medium_portrait/1/2.jpg"
    text = InMemoryOutboundHttp()
    text.reply(url, OutboundResponse(url=url, status=200, body=b"<html>"))
    down = InMemoryOutboundHttp()
    down.reply(url, OutboundHttpError(OutboundFailure.TIMEOUT))

    with pytest.raises(NotFoundError):
        await TvmazeProvider(InMemoryOutboundHttp()).image("../etc/passwd")
    with pytest.raises(NotFoundError):
        await TvmazeProvider(world(url, b"", 404)).image("1~2.jpg")
    for http in (text, down):
        with pytest.raises(ProviderUnavailableError):
            await TvmazeProvider(http).image("1~2.jpg")


@pytest.mark.parametrize(
    ("status", "failure"),
    [(429, SourceFailure.RATE_LIMITED), (503, SourceFailure.UNREACHABLE)],
)
async def test_a_refusal_is_recorded_without_the_query(
    status: int, failure: SourceFailure
) -> None:
    """Only the kind of failure is logged."""
    http = world(f"{API}/search/shows", [], status)

    with capture_logs() as logs, pytest.raises(ProviderUnavailableError) as raised:
        await TvmazeProvider(http).search("tv", "private words")

    assert raised.value.failure is failure
    assert "private words" not in str(logs)


async def test_an_unreadable_reply_is_unavailable() -> None:
    """A page where JSON was expected."""
    http = world(f"{API}/search/shows", b"<html>")

    with pytest.raises(ProviderUnavailableError):
        await TvmazeProvider(http).search("tv", "x")


async def test_a_kind_it_does_not_search_is_refused() -> None:
    """Films are another source's."""
    with pytest.raises(UnknownRecordKindError):
        await TvmazeProvider(InMemoryOutboundHttp()).search("movie", "x")


def season(number: int, **extra: object) -> dict[str, object]:
    """A season as TVmaze writes one."""
    return {"id": 700 + number, "number": number, "name": "", **extra}


def episode(own: int, in_season: int, number: int) -> dict[str, object]:
    """An episode as TVmaze writes one."""
    return {
        "id": own,
        "name": f"Episode {own}",
        "season": in_season,
        "number": number,
        "airdate": "2008-01-20",
        "runtime": 60,
        "summary": "<p>It begins.</p>",
        "url": f"https://www.tvmaze.com/episodes/{own}/x",
        "image": {"medium": f"{PICTURE}/medium_landscape/4/{own}.jpg"},
    }


SEASON_TWO = season(
    2,
    premiereDate="2009-03-08",
    endDate="2009-05-31",
    episodeOrder=13,
    network={"name": "AMC"},
    summary="<p>Deeper in.</p>",
    url="https://www.tvmaze.com/seasons/702/x",
    image={"medium": f"{PICTURE}/medium_portrait/4/9.jpg"},
)
SHOW_WITH_PARTS = {
    "id": 169,
    "name": "Breaking Bad",
    "_embedded": {
        "seasons": [season(1), SEASON_TWO, {"id": 1}],
        "episodes": [episode(11, 1, 1), episode(21, 2, 1), episode(22, 2, 2), {}],
    },
}
EPISODE = {**episode(22, 2, 2), "_embedded": {"show": {"id": 169, "name": "BB"}}}
ONE_EPISODE = f"{API}/episodes/22"
BY_NAME = f"{API}/singlesearch/shows"
PARTS = f"{API}/shows/169"


@pytest.mark.parametrize(
    ("count", "listed", "total"), [(91, 91, None), (501, 500, 501)]
)
async def test_a_long_season_lists_every_episode_or_says_how_many(
    count: int, listed: int, total: int | None
) -> None:
    """A daily show's season runs to hundreds."""
    episodes = [episode(1000 + n, 2, n) for n in range(1, count + 1)]
    embedded = {"seasons": [SEASON_TWO], "episodes": episodes}
    http = world(PARTS, {**SHOW_WITH_PARTS, "_embedded": embedded})

    page = await TvmazeProvider(http).record("season", "169-2")

    _, group = page.related
    assert (len(group.records), group.total) == (listed, total)


@pytest.mark.parametrize(
    ("kind", "text", "found"),
    [
        ("season", "Breaking Bad", ["169-1", "169-2"]),
        ("season", "Breaking Bad Season 2", ["169-2"]),
        ("season", "Breaking Bad: series 2", ["169-2"]),
        ("season", "Breaking Bad S2E2", ["169-2"]),
        ("episode", "Breaking Bad", ["11", "21", "22"]),
        ("episode", "Breaking Bad - S02", ["21", "22"]),
        ("episode", "Breaking Bad S02E02", ["22"]),
        ("episode", "Breaking Bad 2x02", ["22"]),
        ("episode", "Breaking Bad season 2, episode 2", ["22"]),
    ],
)
async def test_seasons_and_episodes_are_found_by_their_series(
    kind: str, text: str, found: list[str]
) -> None:
    """The series by name, its parts read with it, narrowed by the numbers given."""
    http = world(BY_NAME, SHOW_WITH_PARTS)

    result = await TvmazeProvider(http).search(kind, text)

    assert [c.external_id for c in result] == found
    assert [dict(r.params or {}) for r in http.requests] == [
        {"q": "Breaking Bad", "embed": f"{kind}s"}
    ]


async def test_a_season_and_an_episode_say_which_they_are() -> None:
    """A season carries its series' name, an episode its numbers."""
    provider = TvmazeProvider(world(BY_NAME, SHOW_WITH_PARTS))

    [two] = await provider.search("season", "Breaking Bad S2")
    [first] = await provider.search("episode", "Breaking Bad", limit=1)

    assert (two.title, two.details, two.image) == (
        "Breaking Bad: Season 2",
        ("2009 · 13 episodes", "Deeper in."),
        "4~9.jpg",
    )
    assert (first.title, first.details[0]) == (
        "Episode 11",
        "Breaking Bad · S01E01 · 2008",
    )
    assert (first.image, first.identifiers) == ("w~4~11.jpg", ("tvmazeepisode:11",))


@pytest.mark.parametrize(
    ("kind", "text"),
    [("season", "tvmaze:169"), ("season", "shows/169"), ("episode", "shows/169 S2")],
)
async def test_a_pasted_series_lists_its_parts(kind: str, text: str) -> None:
    """For two series of one name, the address says which."""
    http = world(PARTS, SHOW_WITH_PARTS)

    result = await TvmazeProvider(http).search(kind, text)

    assert result
    assert http.requests[0].params == {"embed": f"{kind}s"}


@pytest.mark.parametrize(
    "text", ["tvmaze:22", "https://www.tvmaze.com/episodes/22/x", "episodes/22"]
)
async def test_a_pasted_episode_is_read_with_its_series(text: str) -> None:
    """One request, the series embedded."""
    http = world(ONE_EPISODE, EPISODE)

    [found] = await TvmazeProvider(http).search("episode", text)

    assert found.details[0] == "BB · S02E02 · 2008"
    assert http.requests[0].params == {"embed": "show"}


async def test_a_series_or_episode_that_is_not_there_finds_nothing() -> None:
    """An empty answer to a search."""
    no_series = world(BY_NAME, {}, 404)
    no_episode = world(ONE_EPISODE, {}, 404)

    assert await TvmazeProvider(no_series).search("season", "Nothing") == []
    assert await TvmazeProvider(no_episode).search("episode", "tvmaze:22") == []


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("episode", "tvmaze:22"),
        ("episode", "people/1"),
        ("season", "people/1"),
        ("season", "episodes/22"),
    ],
)
async def test_a_part_that_names_something_else_is_not_asked_for(
    kind: str, text: str
) -> None:
    """Another kind of record, or a later page of one record."""
    http = InMemoryOutboundHttp()

    assert await TvmazeProvider(http).search(kind, text, offset=10) == []
    assert http.requests == []


async def test_an_episode_is_found_by_its_number_and_a_season_is_not() -> None:
    """Only TVmaze states these numbers."""
    http = world(ONE_EPISODE, EPISODE)
    provider = TvmazeProvider(http)

    found = await provider.find("episode", ["tvmazeepisode:22"])

    assert [c.external_id for c in found] == ["22"]
    assert await provider.find("season", ["tvmazeseason:702"]) == []
    assert len(http.requests) == 1


async def test_a_season_is_fetched_by_its_series_and_number() -> None:
    """The season's own facts, with the series it belongs to."""
    http = world(PARTS, SHOW_WITH_PARTS)

    record = await TvmazeProvider(http).fetch("season", "169-2")

    assert http.requests[0].params == {"embed[0]": "seasons"}
    assert record.fields == {
        "url": "https://www.tvmaze.com/seasons/702/x",
        "name": "Breaking Bad: Season 2",
        "series": "Breaking Bad",
        "season_number": 2,
        "overview": "Deeper in.",
        "air_date": "2009-03-08",
        "air_year": 2009,
        "last_air_date": "2009-05-31",
        "number_of_episodes": 13,
        "networks": ["AMC"],
    }
    assert (record.image, record.identifiers) == ("4~9.jpg", ())


async def test_an_episode_is_fetched_with_its_numbers() -> None:
    """A page elsewhere is not taken for its own."""
    body = {**EPISODE, "url": "https://elsewhere.example/1"}

    record = await TvmazeProvider(world(ONE_EPISODE, body)).fetch("episode", "22")

    fields = record.fields
    assert fields["url"] == "https://www.tvmaze.com/episodes/22"
    assert (fields["series"], fields["season_number"]) == ("BB", 2)
    assert (fields["episode_number"], fields["runtime"]) == (2, 60)
    assert record.identifiers == ("tvmazeepisode:22",)


async def test_a_season_page_links_its_series_and_episodes() -> None:
    """Only that season's episodes."""
    http = world(PARTS, SHOW_WITH_PARTS)

    page = await TvmazeProvider(http).record("season", "169-2")

    series, episodes = page.related
    assert [c.external_id for c in series.records] == ["169"]
    assert [c.external_id for c in episodes.records] == ["21", "22"]
    assert page.summary == "Deeper in."
    assert page.record.details == ("2009 · 13 episodes",)
    assert len(http.requests) == 1


async def test_an_episode_page_links_its_series_and_season() -> None:
    """Both are named from the one reply."""
    provider = TvmazeProvider(world(ONE_EPISODE, EPISODE))

    page = await provider.record("episode", "22")

    series, its_season = page.related
    assert [(c.external_id, c.title) for c in series.records] == [("169", "BB")]
    assert [(c.external_id, c.title) for c in its_season.records] == [
        ("169-2", "BB: Season 2")
    ]


@pytest.mark.parametrize(
    ("kind", "number", "url", "body", "status"),
    [
        ("season", "169", PARTS, {}, 200),
        ("season", "169-9", PARTS, SHOW_WITH_PARTS, 200),
        ("season", "169-1", PARTS, {}, 404),
        ("episode", "x", ONE_EPISODE, {}, 200),
        ("episode", "22", ONE_EPISODE, {}, 404),
    ],
)
async def test_a_missing_part_is_not_found(
    kind: str, number: str, url: str, body: object, status: int
) -> None:
    """A bad number, a season the series lacks, or a missing reply."""
    with pytest.raises(NotFoundError):
        await TvmazeProvider(world(url, body, status)).fetch(kind, number)


async def test_a_nameless_episode_is_unreadable() -> None:
    """It could not be shown."""
    provider = TvmazeProvider(world(ONE_EPISODE, {"id": 22}))

    with pytest.raises(ProviderUnavailableError):
        await provider.fetch("episode", "22")


async def test_a_wide_picture_is_read_at_its_own_small_size() -> None:
    """An episode's still."""
    small = f"{PICTURE}/medium_landscape/4/11.jpg"

    picture = await TvmazeProvider(world(small, b"wide")).image("w~4~11.jpg")

    assert picture.data == b"wide"
