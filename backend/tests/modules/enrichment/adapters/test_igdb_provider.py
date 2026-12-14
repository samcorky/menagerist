"""IGDB as a source: how it signs in, what it asks and what it reads."""

import json
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qs

import pytest
import time_machine
from structlog.testing import capture_logs

from app.modules.enrichment.adapters.providers.igdb_provider import (
    TOKEN_URL,
    IgdbProvider,
)
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import Localisation, RegionalRelease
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

GAMES = "https://api.igdb.com/v4/games"
SECRET = "not-a-real-twitch-secret"
# Shaped as IGDB's documentation shows a game; not a recorded reply.
GAME = {
    "id": 1942,
    "name": "The Witcher 3: Wild Hunt",
    "summary": "A story-driven open world role-playing game.",
    "first_release_date": 1431993600,
    "platforms": [{"id": 6, "name": "PC"}, {"id": 48, "name": "PlayStation 4"}],
    "genres": [{"id": 12, "name": "Role-playing (RPG)"}, "stray"],
    "url": "https://www.igdb.com/games/the-witcher-3-wild-hunt",
    "cover": {"id": 89386, "image_id": "co1wyy"},
}
UPLOADS = "https://images.igdb.com/igdb/image/upload"
COVER = f"{UPLOADS}/t_cover_big/co1wyy.jpg"
LARGE_COVER = f"{UPLOADS}/t_1080p/co1wyy.jpg"


def served(url: str, body: object, status: int = 200) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for anything else)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return OutboundResponse(url=url, status=status, body=raw)


class Igdb(InMemoryOutboundHttp):
    """Twitch giving numbered tokens, and IGDB answering with `replies` in turn."""

    def __init__(self, *replies: tuple[object, int], lasts: int = 3600) -> None:
        super().__init__()
        self._left = list(replies) or [([GAME], 200)]
        self._lasts = lasts
        self.tokens = 0

    async def post(
        self,
        url: str,
        *,
        content: bytes,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> OutboundResponse:
        """Answer as Twitch or IGDB would."""
        if url == TOKEN_URL:
            self.tokens += 1
            token = {"access_token": f"token-{self.tokens}", "expires_in": self._lasts}
            self.reply(url, served(url, token))
        else:
            body, status = self._left.pop(0) if len(self._left) > 1 else self._left[0]
            self.reply(url, served(url, body, status))
        return await super().post(
            url, content=content, headers=headers, max_bytes=max_bytes
        )


def igdb(http: InMemoryOutboundHttp) -> IgdbProvider:
    """A provider with an application set."""
    return IgdbProvider(http, "an-id", SECRET)


def test_it_describes_itself_as_keyed_and_credits_igdb() -> None:
    """It needs both halves of the application, and credits IGDB."""
    provider = igdb(InMemoryOutboundHttp())
    info = provider.info

    assert (info.key, info.needs_api_key, provider.has_api_key) == ("igdb", True, True)
    assert [kind.key for kind in info.kinds] == ["game", "platform", "company"]
    assert (info.pictures_saveable, info.attribution) == (True, "Data from IGDB.com.")
    for half in (("an-id", None), (None, SECRET)):
        assert IgdbProvider(InMemoryOutboundHttp(), *half).has_api_key is False


async def test_it_signs_in_with_the_secret_in_the_body_and_searches() -> None:
    """The token goes on each query, which is a POST of IGDB's own language."""
    http = Igdb()

    [found] = await igdb(http).search("game", "witcher", limit=5)

    token, query = http.requests
    assert token.url == TOKEN_URL
    assert SECRET not in token.url
    assert parse_qs(token.content.decode()) == {
        "client_id": ["an-id"],
        "client_secret": [SECRET],
        "grant_type": ["client_credentials"],
    }
    assert (query.method, query.url) == ("POST", GAMES)
    assert query.headers["Authorization"] == "Bearer token-1"
    assert query.headers["Client-ID"] == "an-id"
    assert query.content.decode() == (
        'search "witcher"; fields name,summary,first_release_date,platforms.name,url,'
        + "game_type.type,total_rating_count,cover.image_id; "
        + "where version_parent = null; limit 100;"
    )
    assert (found.external_id, found.title) == ("1942", "The Witcher 3: Wild Hunt")
    assert found.details == (
        "2015",
        "PC, PlayStation 4",
        "A story-driven open world role-playing game.",
    )
    assert (found.url, found.image) == (GAME["url"], "co1wyy")


async def test_the_best_known_come_first_a_window_at_a_time() -> None:
    """A mod IGDB lists first goes below the game it is named for."""
    mod = {"id": 1, "name": "Red Extended", "game_type": {"type": "Mod"}}
    remake = {"id": 2, "name": "Red Remade", "total_rating_count": 40}
    original = {
        "id": 3,
        "name": "Red",
        "total_rating_count": 600,
        "game_type": {"type": "Main Game"},
    }
    provider = igdb(Igdb(([mod, remake, original], 200)))

    found = await provider.search("game", "red")

    assert [c.title for c in found] == ["Red", "Red Remade", "Red Extended"]
    assert (found[0].details, found[2].details) == ((), ("Mod",))
    later = await provider.search("game", "red", limit=1, offset=1)
    assert [c.title for c in later] == ["Red Remade"]


async def test_what_is_typed_cannot_end_the_query() -> None:
    """Quotes, backslashes and new lines are dropped from the searched text."""
    http = Igdb()

    await igdb(http).search("game", 'a"; where id = 1;\\\n"')

    assert http.requests[1].content.decode().startswith('search "a ; where id = 1;"; ')
    assert await igdb(http).search("game", ' " ') == []


async def test_a_token_is_kept_until_it_is_about_to_run_out() -> None:
    """One sign-in serves many queries."""
    http = Igdb(lasts=3600)
    provider = igdb(http)

    with time_machine.travel("2026-12-14 12:00Z", tick=False) as clock:
        await provider.search("game", "a")
        clock.shift(timedelta(minutes=54))
        await provider.search("game", "b")
        assert http.tokens == 1
        clock.shift(timedelta(minutes=2))
        await provider.search("game", "c")

    assert http.tokens == 2


async def test_a_refused_token_is_replaced_once() -> None:
    """Twitch may revoke one before its time."""
    http = Igdb(([], 401), ([GAME], 200))

    assert len(await igdb(http).search("game", "a")) == 1
    assert http.tokens == 2

    with pytest.raises(ProviderUnavailableError) as raised:
        await igdb(Igdb(([], 401))).search("game", "a")
    assert raised.value.failure is SourceFailure.KEY_REJECTED


async def test_a_game_is_fetched_by_its_number() -> None:
    """Its date is a day, and odd entries are left out."""
    http = Igdb()

    record = await igdb(http).fetch("game", "1942")

    assert http.requests[1].content.decode().endswith("where id = 1942;")
    assert record.fields == {
        "title": "The Witcher 3: Wild Hunt",
        "summary": "A story-driven open world role-playing game.",
        "release_date": "2015-05-19",
        "platforms": ["PC", "PlayStation 4"],
        "genres": ["Role-playing (RPG)"],
        "developers": [],
        "publishers": [],
        "series": [],
        "age_ratings": [],
        "url": GAME["url"],
    }
    assert record.image == "co1wyy"
    page = await igdb(Igdb()).record("game", "1942")
    assert (page.record.title, page.summary) == (GAME["name"], GAME["summary"])
    # The summary is not also the last line under the title.
    assert page.record.details == ("2015", "PC, PlayStation 4")


async def test_a_games_numbers_elsewhere_are_kept_as_shared_ids() -> None:
    """Stores that number a game once are kept; a shop's editions and video are not."""

    def other(source: str, uid: str) -> dict[str, object]:
        return {"uid": uid, "external_game_source": {"name": source}}

    elsewhere = [
        other("Steam", "292030"),
        other("GOG", "1207664663"),
        other("Epic Games Store", "Abc123"),
        other("GiantBomb", "41484"),
        other("Amazon", "B00WTI3SGO"),
        other("Twitch", "115977"),
        other("Steam", "not a number"),
        {"uid": "5"},
    ]
    http = Igdb(([GAME | {"external_games": elsewhere}], 200))

    record = await igdb(http).fetch("game", "1942")

    assert record.identifiers == (
        "epicgames:abc123",
        "giantbomb:41484",
        "gog:1207664663",
        "steam:292030",
    )
    assert "external_games.uid" in http.requests[1].content.decode()


async def test_a_games_regional_releases_are_read() -> None:
    """A date per region and platform, and a title or cover where a region has one."""

    def released(region: str, date: int, status: str = "Full Release") -> object:
        return {
            "date": date,
            "platform": {"name": "Nintendo 64"},
            "release_region": {"region": region},
            "status": {"name": status},
        }

    def local(identifier: str, name: str | None, cover: str) -> object:
        return {
            "name": name,
            "region": {"identifier": identifier},
            "cover": {"image_id": cover},
        }

    game = GAME | {
        "release_dates": [
            released("japan", 911606400),
            released("china", 912470400, "Cancelled"),
            {"release_region": {"region": "europe"}},
        ],
        "game_localizations": [
            local("EU", None, "co54wx"),
            local("ja-JP", "Toki no Ocarina", "not a picture"),
            local("fr-FR", "Ailleurs", "co1abc"),
        ],
    }

    record = await igdb(Igdb(([game], 200))).fetch("game", "1942")

    assert record.releases == (
        RegionalRelease(region="japan", date="1998-11-21", platform="Nintendo 64"),
    )
    assert record.localisations == (
        Localisation(region="europe", image="co54wx"),
        Localisation(region="japan", title="Toki no Ocarina"),
    )


async def test_a_sparse_or_odd_game_still_reads() -> None:
    """Missing and foreign values are empty; a row with no name is no result."""
    odd = {
        "id": 7,
        "name": " Bare ",
        "url": "https://elsewhere.test/x",
        "first_release_date": 10**20,
    }
    undated = {"id": 9, "name": "Undated", "game_type": "odd"}
    rows = [odd, {"id": 8}, {"name": "No number"}, 3, undated]

    found = await igdb(Igdb((rows, 200))).search("game", "a")

    assert [(c.title, c.details, c.url) for c in found] == [
        ("Bare", (), None),
        ("Undated", (), None),
    ]
    with pytest.raises(ProviderUnavailableError):
        await igdb(Igdb(([{"id": 8}], 200))).record("game", "8")


@pytest.mark.parametrize("number", ["x", "0", "1;", "9" * 13])
async def test_what_is_not_a_number_is_never_asked(number: str) -> None:
    """So nothing typed reaches a query."""
    http = Igdb()

    with pytest.raises(NotFoundError):
        await igdb(http).fetch("game", number)
    assert http.requests == []


async def test_a_game_that_is_not_there_is_not_found() -> None:
    """IGDB answers with an empty list."""
    with pytest.raises(NotFoundError):
        await igdb(Igdb(([], 200))).fetch("game", "1")


async def test_only_games_are_searched_and_no_shared_id_is_looked_up() -> None:
    """Those come later."""
    provider = igdb(InMemoryOutboundHttp())

    with pytest.raises(UnknownRecordKindError):
        await provider.search("film", "a")
    assert await provider.find("game", ["imdb:tt1"]) == []


def picture(body: bytes, status: int = 200, kind: str = "image/jpeg") -> IgdbProvider:
    """A provider whose picture host answers for the cover."""
    http = InMemoryOutboundHttp()
    headers = {"content-type": kind}
    reply = OutboundResponse(url=COVER, status=status, body=body, headers=headers)
    http.reply(COVER, reply)
    return igdb(http)


async def test_a_cover_is_fetched_without_any_credential() -> None:
    """It is on a public picture host, and what is kept is the larger one."""
    http = InMemoryOutboundHttp()
    headers = {"content-type": "image/jpeg"}
    for url, body in ((COVER, b"small"), (LARGE_COVER, b"large")):
        reply = OutboundResponse(url=url, status=200, body=body, headers=headers)
        http.reply(url, reply)
    provider = igdb(http)

    assert provider.info.pictures_saveable
    small, large = await provider.image("co1wyy"), await provider.large_image("co1wyy")
    assert (small.data, large.data) == (b"small", b"large")
    assert large.content_type == "image/jpeg"
    assert [request.headers for request in http.requests] == [{}, {}]


@pytest.mark.parametrize("ref", ["../secret", "CO1", "a.jpg", "", "a" * 65])
async def test_only_a_picture_name_is_asked_for(ref: str) -> None:
    """So nothing else on the host can be reached."""
    http = InMemoryOutboundHttp()

    with pytest.raises(NotFoundError):
        await igdb(http).image(ref)
    assert http.requests == []


async def test_a_missing_or_odd_cover_is_said_so() -> None:
    """A 404 is not found; a page or a failure is unavailable."""
    with pytest.raises(NotFoundError):
        await picture(b"", 404).image("co1wyy")
    for broken in (picture(b"<html>", kind="text/html"), picture(b"", 500)):
        with pytest.raises(ProviderUnavailableError):
            await broken.image("co1wyy")


async def test_without_an_application_nothing_is_sent() -> None:
    """The person is told what an administrator has to do."""
    http = InMemoryOutboundHttp()

    with pytest.raises(ProviderUnavailableError) as raised:
        await IgdbProvider(http, None, None).search("game", "a")

    assert raised.value.failure is SourceFailure.KEY_MISSING
    assert http.requests == []


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (400, SourceFailure.KEY_REJECTED),
        (403, SourceFailure.KEY_REJECTED),
        (503, SourceFailure.UNREACHABLE),
    ],
)
async def test_a_failed_sign_in_says_which_kind(
    status: int, failure: SourceFailure
) -> None:
    """A wrong application is told apart from Twitch down, and no secret is logged."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, served(TOKEN_URL, {}, status))

    with capture_logs() as logs, pytest.raises(ProviderUnavailableError) as raised:
        await igdb(http).search("game", "a")

    assert raised.value.failure is failure
    assert SECRET not in str(logs)


@pytest.mark.parametrize(
    "token", [{}, {"access_token": "t"}, {"access_token": "t", "expires_in": "soon"}]
)
async def test_a_sign_in_reply_without_a_token_is_unreadable(token: object) -> None:
    """Nothing is asked of IGDB with half a token."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, served(TOKEN_URL, token))

    with pytest.raises(ProviderUnavailableError) as raised:
        await igdb(http).search("game", "a")

    assert raised.value.failure is SourceFailure.UNREADABLE


@pytest.mark.parametrize(
    ("body", "status", "failure", "wait"),
    [
        ({"message": "slow"}, 429, SourceFailure.RATE_LIMITED, 1),
        ({}, 500, SourceFailure.UNREACHABLE, None),
        ({"not": "a list"}, 200, SourceFailure.UNREADABLE, None),
    ],
)
async def test_a_failed_query_says_which_kind(
    body: object, status: int, failure: SourceFailure, wait: int | None
) -> None:
    """A refusal for going too fast asks for a moment."""
    with pytest.raises(ProviderUnavailableError) as raised:
        await igdb(Igdb((body, status))).search("game", "a")

    assert (raised.value.failure, raised.value.retry_after) == (failure, wait)


async def test_an_unreachable_twitch_is_unreachable() -> None:
    """A transport failure is not the application's fault."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, OutboundHttpError(OutboundFailure.TIMEOUT))

    with pytest.raises(ProviderUnavailableError) as raised:
        await igdb(http).search("game", "a")

    assert raised.value.failure is SourceFailure.TIMEOUT


class Catalogue(Igdb):
    """IGDB answering for platforms and companies, one list of rows each."""

    def __init__(self, **rows: list[object]) -> None:
        super().__init__()
        self.rows = rows

    async def post(
        self,
        url: str,
        *,
        content: bytes,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> OutboundResponse:
        """Answer for the endpoint asked, after signing in."""
        rows = self.rows.get(url.rsplit("/", 1)[-1])
        if rows is not None:
            self._left = [(rows, 200)]
        return await super().post(
            url, content=content, headers=headers, max_bytes=max_bytes
        )


SNES = {
    "id": 19,
    "name": "Super Nintendo Entertainment System",
    "abbreviation": "SNES",
    "generation": 4,
    "platform_family": {"name": "Nintendo"},
    "platform_logo": {"image_id": "ifw2"},
    "url": "https://www.igdb.com/platforms/snes",
}
NINTENDO = {
    "id": 70,
    "name": "Nintendo",
    "description": "Cards, then games.",
    "start_date": -2500000000,
    "logo": {"image_id": "cl8bi"},
    "url": "https://www.igdb.com/companies/nintendo",
}


async def test_the_platform_called_what_was_typed_comes_first() -> None:
    """IGDB puts an add-on for the SNES above the SNES."""
    add_on = {"id": 131, "name": "Super NES CD-ROM System"}
    provider = igdb(Catalogue(platforms=[add_on, SNES]))

    found = await provider.search("platform", "snes")

    assert [c.title for c in found] == [SNES["name"], add_on["name"]]
    assert found[0].details == ("SNES", "Nintendo", "Generation 4")
    assert (found[0].image, found[1].image) == ("logo_ifw2", None)


async def test_companies_are_matched_by_name_the_exact_one_first() -> None:
    """IGDB's search does not cover them."""
    studios: list[object] = [
        {"id": 1, "name": "Nintendo EAD"},
        {"id": 2, "name": "Nintendo SPD", "logo": {"image_id": "cl1"}},
        NINTENDO,
    ]
    http = Catalogue(companies=studios)

    found = await igdb(http).search("company", "nintendo")

    assert [c.title for c in found] == ["Nintendo", "Nintendo SPD", "Nintendo EAD"]
    assert found[0].details == ("Founded 1890", "Cards, then games.")
    assert (
        http.requests[-1]
        .content.decode()
        .endswith('where name ~ *"nintendo"*; limit 500;')
    )


async def test_a_platform_and_a_company_are_read_with_their_logos() -> None:
    """Each has fields of its own."""
    provider = igdb(Catalogue(platforms=[SNES], companies=[NINTENDO]))

    platform = await provider.fetch("platform", "19")
    company = await provider.fetch("company", "70")
    page = await provider.record("company", "70")

    assert (platform.image, company.image) == ("logo_ifw2", "logo_cl8bi")
    assert platform.fields["abbreviation"] == "SNES"
    assert (platform.fields["family"], platform.fields["generation"]) == (
        "Nintendo",
        4,
    )
    assert company.fields["founded"] == "1890-10-11"
    assert (page.summary, page.related) == ("Cards, then games.", ())


async def test_a_game_brings_who_made_it_its_series_and_its_ratings() -> None:
    """Its page lists those and its platforms as records of their own."""
    game = {
        **GAME,
        "franchises": [],
        "collections": [{"name": "The Witcher"}],
        "platforms": [SNES],
        "involved_companies": [
            {"developer": True, "publisher": True, "company": NINTENDO},
            {"publisher": True, "company": {"id": 71, "name": "Bandai"}},
            {"company": {"id": 72, "name": "Porting house"}},
            {"developer": True},
        ],
        "age_ratings": [
            {"organization": {"name": "USK"}, "rating_category": {"rating": "6"}},
            {"organization": {"name": "ESRB"}, "rating_category": {"rating": "E"}},
            {"organization": {"name": "PEGI"}, "rating_category": {"rating": "12"}},
        ],
    }
    provider = igdb(Igdb(([game], 200)))

    fields = (await provider.fetch("game", "1942")).fields
    page = await provider.record("game", "1942")

    assert fields["developers"] == ["Nintendo"]
    assert fields["publishers"] == ["Nintendo", "Bandai"]
    assert fields["series"] == ["The Witcher"]
    assert fields["age_ratings"] == ["PEGI 12", "ESRB E"]
    platforms, companies = page.related
    assert (platforms.kind, platforms.records[0].image) == ("platform", "logo_ifw2")
    assert [(c.title, c.link_detail) for c in companies.records] == [
        ("Nintendo", "Developer and publisher"),
        ("Bandai", "Publisher"),
    ]


@pytest.mark.parametrize(
    ("ref", "address"),
    [("logo_cl8bi", "t_logo_med/cl8bi.png"), ("co1wyy", "t_cover_big/co1wyy.jpg")],
)
async def test_a_logo_is_asked_for_as_a_png(ref: str, address: str) -> None:
    """So it keeps its transparency."""
    http = InMemoryOutboundHttp()
    url = f"{UPLOADS}/{address}"
    headers = {"content-type": "image/png"}
    http.reply(url, OutboundResponse(url=url, status=200, body=b"x", headers=headers))

    assert (await igdb(http).image(ref)).data == b"x"


@pytest.mark.parametrize(
    ("versions", "logo"),
    [
        ([("iQue Player", "late"), ("Initial version", "first")], "first"),
        ([("Slim", "late"), (SNES["name"], "first")], "first"),
        ([("Jr.", "late"), ("SNES (original European version)", "first")], "first"),
        ([("Initial version", None), ("Slim", "late")], "ifw2"),
    ],
)
async def test_a_platform_shows_the_logo_of_its_first_model(
    versions: list[tuple[str, str | None]], logo: str
) -> None:
    """IGDB's main logo is often a late one."""
    models = [
        {"name": name, "platform_logo": {"image_id": ref} if ref else None}
        for name, ref in versions
    ]
    provider = igdb(Catalogue(platforms=[{**SNES, "versions": models}]))

    [found] = await provider.search("platform", "snes")

    assert found.image == f"logo_{logo}"
