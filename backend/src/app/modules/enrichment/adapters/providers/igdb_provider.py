"""IGDB as an enrichment source: video games, their platforms and companies.

IGDB belongs to Twitch and is asked with the access token of the owner's own Twitch
application: the server gets one with the client ID and secret, keeps it in memory
until it is about to run out, and gets another when it is refused. Every request is a
`POST`; a query is written in IGDB's own language, Apicalypse. A game's cover may
be kept as the item's own media (`pictures_saveable`): IGDB asks users to store and
serve its data themselves.

IGDB's own order of search results puts mods and add-ons above the game they are
named for, so one larger batch is asked for and put in order of how many people have
rated each. Another edition of a game is left out. IGDB's search does not cover
companies, so those are matched by name.

A platform's or company's picture is its logo, asked for as a PNG so that it keeps
its transparency, and named `logo_...` to tell it from a cover. IGDB's main logo for
a platform is often a late model's (the iQue Player's for the Nintendo 64), so the
original model's is preferred.
"""

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from urllib.parse import urlencode

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    MAX_PICTURE_BYTES,
    picture_type,
    shorten,
    string_or_none,
    whole_number,
)
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    Localisation,
    ProviderImage,
    ProviderInfo,
    RecordKind,
    RegionalRelease,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.record_identifiers import identifiers
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    checked_post,
    json_array,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://api.igdb.com/v4"
TOKEN_URL: Final = "https://id.twitch.tv/oauth2/token"
SITE_URL: Final = "https://www.igdb.com"
_HOST: Final = "api.igdb.com"
_PICTURE_HOST: Final = "images.igdb.com"
# A cover 264 by 374, enough for a result on a sharp screen.
_UPLOADS: Final = f"https://{_PICTURE_HOST}/igdb/image/upload"
_COVERS: Final = f"{_UPLOADS}/t_cover_big"
# What is kept: the cover as large as IGDB sends it, within 1080 lines.
_LARGE_COVERS: Final = f"{_UPLOADS}/t_1080p"
_LOGO: Final = "logo_"
_LOGOS: Final = f"{_UPLOADS}/t_logo_med"
_PICTURE_REF: Final = re.compile(r"(?:logo_)?[a-z0-9]{1,64}")
_TOKEN_HOST: Final = "id.twitch.tv"
MAX_BODY_BYTES: Final = 2_097_152
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# How many matches are read to be put in order; a search goes no deeper.
_POOL: Final = 100
# Companies are matched anywhere in the name and come unsorted, so as many as IGDB
# sends are read, or "sega" would not reach Sega past its many studios.
_COMPANY_POOL: Final = 500
_RECORD_ID: Final = re.compile(r"[1-9][0-9]{0,11}")
# What would end or escape the quoted text of a query.
_UNQUOTABLE: Final = re.compile(r'["\\\x00-\x1f]+')
# A token is replaced this long before it runs out.
_TOKEN_MARGIN: Final = timedelta(minutes=5)
_RATE_WINDOW: Final = 1
_SEARCH_FIELDS: Final = (
    "name,summary,first_release_date,platforms.name,url,game_type.type,"
    + "total_rating_count,cover.image_id"
)
_GAME_FIELDS: Final = (
    f"{_SEARCH_FIELDS},genres.name,franchises.name,collections.name,"
    + "involved_companies.developer,involved_companies.publisher,"
    + "involved_companies.company.name,involved_companies.company.url,"
    + "involved_companies.company.logo.image_id,"
    + "platforms.url,platforms.platform_logo.image_id,"
    + "platforms.versions.name,platforms.versions.platform_logo.image_id,"
    + "age_ratings.organization.name,age_ratings.rating_category.rating,"
    + "external_games.uid,external_games.external_game_source.name,"
    + "release_dates.date,release_dates.platform.name,"
    + "release_dates.release_region.region,release_dates.status.name,"
    + "game_localizations.name,game_localizations.region.identifier,"
    + "game_localizations.cover.image_id"
)
# The regions IGDB gives a title and cover of their own, by its identifier for each.
_LOCALES: Final = {"EU": "europe", "ja-JP": "japan", "ko-KR": "korea"}
# IGDB's names for the other places that number a game, by the shared id each gives.
# Amazon numbers each boxed edition apart, so it names no game.
_ELSEWHERE: Final = {
    "Steam": "steam",
    "GOG": "gog",
    "Epic Games Store": "epicgames",
    "GiantBomb": "giantbomb",
}
_PLATFORM_FIELDS: Final = (
    "name,abbreviation,alternative_name,generation,platform_family.name,summary,url,"
    + "platform_logo.image_id,versions.name,versions.platform_logo.image_id"
)
_COMPANY_FIELDS: Final = "name,description,start_date,url,logo.image_id"
# The boards whose marks are on boxes sold in Europe and North America.
_RATING_BOARDS: Final = ("PEGI", "ESRB")
# Where each kind is asked for, and what of it.
_ENDPOINTS: Final = {
    "game": ("games", _GAME_FIELDS),
    "platform": ("platforms", _PLATFORM_FIELDS),
    "company": ("companies", _COMPANY_FIELDS),
}
_UNREACHABLE: Final = "IGDB could not be reached just now. Try again later."
_UNREADABLE: Final = "IGDB sent a reply Menagerist could not read."
_NO_KEY: Final = (
    "IGDB has no client ID and secret on this server. An administrator needs to set "
    + "them."
)
_BAD_KEY: Final = "IGDB did not accept the client ID and secret set on this server."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
# Twitch answers a wrong client ID or secret with any of these.
_REFUSED_KEY: Final = frozenset(
    {HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}
)
_INFO: Final = ProviderInfo(
    key="igdb",
    label="IGDB",
    kinds=(
        RecordKind(key="game", label="Games"),
        RecordKind(key="platform", label="Platforms"),
        RecordKind(key="company", label="Companies"),
    ),
    needs_api_key=True,
    pictures_saveable=True,
    attribution="Data from IGDB.com.",
    website=SITE_URL,
    field_names=FIELD_NAMES,
)


class IgdbProvider:
    """Searches IGDB and reads one of its records over the outbound client."""

    def __init__(
        self, http: OutboundHttp, client_id: str | None, client_secret: str | None
    ) -> None:
        """Initialise with the outbound client and the Twitch application, if set."""
        self._http = http.for_service(OutboundService.IGDB)
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._token_ends = datetime.min.replace(tzinfo=UTC)

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """Whether a client ID and secret are both set."""
        return bool(self._client_id and self._client_secret)

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records matching `text`, the likeliest first."""
        _require_kind(kind)
        query = " ".join(_UNQUOTABLE.sub(" ", text[:MAX_TEXT]).split())
        if not query:
            return []
        if kind == "game":
            rows = await self._rows(
                "games",
                f'search "{query}"; fields {_SEARCH_FIELDS}; '
                + f"where version_parent = null; limit {_POOL};",
            )
            ranked = sorted(rows, key=_ratings, reverse=True)
        elif kind == "platform":
            rows = await self._rows(
                "platforms",
                f'search "{query}"; fields {_PLATFORM_FIELDS}; limit {_POOL};',
            )
            ranked = sorted(rows, key=lambda row: not _called(row, query))
        else:
            rows = await self._rows(
                "companies",
                f'fields {_COMPANY_FIELDS}; where name ~ *"{query}"*; '
                + f"limit {_COMPANY_POOL};",
            )
            ranked = sorted(rows, key=lambda row: _company_order(row, query))
        described = (_candidate(kind, row) for row in ranked)
        found = [c for c in described if c is not None]
        start = max(offset, 0)
        return found[start : start + min(max(limit, 1), _MAX_LIMIT)]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Nothing is looked up by another source's id yet."""
        del identifiers
        _require_kind(kind)
        return []

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If IGDB cannot be reached or read.
        """
        row = await self._one(kind, external_id)
        fields = _FIELDS[kind](row)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            image=_picture_of(kind, row),
            identifiers=_shared_ids(row),
            releases=_releases(row),
            localisations=_localisations(row),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return `external_id` as its own page shows it, a game with what made it.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If IGDB cannot be reached or read.
        """
        row = await self._one(kind, external_id)
        found = _candidate(kind, row)
        if found is None:
            raise _unreadable("record has no number or name")
        summary = row.get("description" if kind == "company" else "summary")
        # The page shows the whole summary, so its first line is not repeated above.
        lines = tuple(line for line in found.details if line != shorten(summary))
        related = _related(row) if kind == "game" else ()
        return SourceRecord(
            record=replace(found, details=lines),
            summary=_text(summary),
            related=related,
        )

    async def image(self, ref: str) -> ProviderImage:
        """Return the cover or logo `ref` names, never sending the token.

        Raises:
            NotFoundError: If `ref` is not a picture's name, or there is none.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        size = _LOGOS if ref.startswith(_LOGO) else _COVERS
        return await self._picture(ref, size, MAX_PICTURE_BYTES)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same picture at the larger size worth keeping.

        Raises:
            NotFoundError: If `ref` is not a picture's name, or there is none.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, _LARGE_COVERS, MAX_LARGE_PICTURE_BYTES)

    async def _picture(self, ref: str, size: str, max_bytes: int) -> ProviderImage:
        """Fetch picture `ref` at `size`, never sending the token."""
        if not _PICTURE_REF.fullmatch(ref):
            raise NotFoundError("IGDB has no such picture.")
        try:
            response = await checked_get(
                self._http,
                f"{size}/{ref.removeprefix(_LOGO)}"
                + (".png" if ref.startswith(_LOGO) else ".jpg"),
                host=_PICTURE_HOST,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"picture {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("IGDB has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def _one(self, kind: str, external_id: str) -> dict[str, object]:
        _require_kind(kind)
        msg = f"IGDB has no {kind} '{external_id}'."
        if not _RECORD_ID.fullmatch(external_id):
            raise NotFoundError(msg)
        endpoint, fields = _ENDPOINTS[kind]
        rows = await self._rows(endpoint, f"fields {fields}; where id = {external_id};")
        if not rows:
            raise NotFoundError(msg)
        return rows[0]

    async def _rows(self, endpoint: str, query: str) -> list[dict[str, object]]:
        """Ask `endpoint`, getting a new token once if the one held is refused."""
        response = await self._ask(endpoint, query)
        if response.status == HTTPStatus.UNAUTHORIZED:
            self._token = None
            response = await self._ask(endpoint, query)
            if response.status == HTTPStatus.UNAUTHORIZED:
                raise ProviderUnavailableError(
                    _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                )
        try:
            rows = json_array(response)
        except OutboundReplyError as exc:
            raise _unreadable("not a json array") from exc
        return [row for row in rows if isinstance(row, dict)]

    async def _ask(self, endpoint: str, query: str) -> OutboundResponse:
        token = await self._access_token()
        try:
            return await checked_post(
                self._http,
                f"{BASE_URL}/{endpoint}",
                host=_HOST,
                content=query.encode(),
                headers={
                    "Client-ID": str(self._client_id),
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
                max_bytes=MAX_BODY_BYTES,
                also_return=(HTTPStatus.UNAUTHORIZED,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"query {endpoint}") from exc

    async def _access_token(self) -> str:
        """The token held, or a new one once it is missing or about to run out."""
        if not self._client_id or not self._client_secret:
            raise ProviderUnavailableError(_NO_KEY, failure=SourceFailure.KEY_MISSING)
        now = datetime.now(UTC)
        if self._token and now < self._token_ends:
            return self._token
        # In the body, never the address, so the secret is in no log of addresses.
        form = urlencode(
            {
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "client_credentials",
            }
        )
        try:
            response = await checked_post(
                self._http,
                TOKEN_URL,
                host=_TOKEN_HOST,
                content=form.encode(),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                max_bytes=MAX_BODY_BYTES,
            )
            body = json_object(response)
        except OutboundReplyError as exc:
            if exc.status in _REFUSED_KEY:
                logger.warning("igdb token refused", status=exc.status)
                raise noted(
                    ProviderUnavailableError(
                        _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                    ),
                    "get an access token",
                ) from exc
            raise noted(_unavailable(exc), "get an access token") from exc
        token = string_or_none(body.get("access_token"))
        lasts = whole_number(body.get("expires_in"))
        if token is None or lasts is None:
            raise _unreadable("no token in the reply")
        self._token = token
        self._token_ends = now + timedelta(seconds=lasts) - _TOKEN_MARGIN
        return token


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "igdb request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    wait = _RATE_WINDOW if exc.problem is ReplyProblem.RATE_LIMITED else None
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after or wait,
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("igdb reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"IGDB does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _candidate(
    kind: str, row: dict[str, object], link_detail: str | None = None
) -> Candidate | None:
    """A record as a result shows it; None without a number and a name."""
    number = whole_number(row.get("id"))
    name = _text(row.get("name"))
    if number is None or name is None:
        return None
    return Candidate(
        external_id=str(number),
        title=name,
        details=tuple(line for line in _LINES[kind](row) if line),
        image=_picture_of(kind, row),
        url=_page(row.get("url")),
        link_detail=link_detail,
    )


def _game_lines(row: dict[str, object]) -> tuple[str | None, ...]:
    released = _date(row.get("first_release_date"))
    what = _name(row.get("game_type"), "type")
    return (
        released[:4] if released else None,
        # A remake, a mod or a bundle shares the name of the game itself.
        what if what != "Main Game" else None,
        ", ".join(_names(row.get("platforms"))) or None,
        shorten(row.get("summary")),
    )


def _platform_lines(row: dict[str, object]) -> tuple[str | None, ...]:
    generation = whole_number(row.get("generation"))
    return (
        _text(row.get("abbreviation")),
        _name(row.get("platform_family")),
        f"Generation {generation}" if generation else None,
        shorten(row.get("summary")),
    )


def _company_lines(row: dict[str, object]) -> tuple[str | None, ...]:
    founded = _date(row.get("start_date"))
    return (
        f"Founded {founded[:4]}" if founded else None,
        shorten(row.get("description")),
    )


def _game_fields(row: dict[str, object]) -> dict[str, object]:
    return {
        "title": _text(row.get("name")),
        "summary": _text(row.get("summary")),
        "release_date": _date(row.get("first_release_date")),
        "platforms": _names(row.get("platforms")),
        "genres": _names(row.get("genres")),
        "developers": _names(_companies(row, "developer")),
        "publishers": _names(_companies(row, "publisher")),
        # A franchise is the wider name; a game without one may still be in a series.
        "series": _names(row.get("franchises")) or _names(row.get("collections")),
        "age_ratings": _age_ratings(row.get("age_ratings")),
        "url": _page(row.get("url")),
    }


def _platform_fields(row: dict[str, object]) -> dict[str, object]:
    return {
        "title": _text(row.get("name")),
        "abbreviation": _text(row.get("abbreviation")),
        "family": _name(row.get("platform_family")),
        "generation": whole_number(row.get("generation")),
        "summary": _text(row.get("summary")),
        "url": _page(row.get("url")),
    }


def _company_fields(row: dict[str, object]) -> dict[str, object]:
    return {
        "title": _text(row.get("name")),
        "summary": _text(row.get("description")),
        "founded": _date(row.get("start_date")),
        "url": _page(row.get("url")),
    }


_LINES: Final = {
    "game": _game_lines,
    "platform": _platform_lines,
    "company": _company_lines,
}
_FIELDS: Final = {
    "game": _game_fields,
    "platform": _platform_fields,
    "company": _company_fields,
}


def _objects(value: object) -> list[dict[str, object]]:
    rows = value if isinstance(value, list) else []
    return [row for row in rows if isinstance(row, dict)]


def _companies(row: dict[str, object], role: str) -> list[dict[str, object]]:
    """The companies that had `role` in the game."""
    found = (
        involved.get("company")
        for involved in _objects(row.get("involved_companies"))
        if involved.get(role)
    )
    return [company for company in found if isinstance(company, dict)]


def _related(row: dict[str, object]) -> tuple[RelatedRecords, ...]:
    """The game's platforms, and who developed and published it."""
    platforms = [
        _candidate("platform", platform) for platform in _objects(row.get("platforms"))
    ]
    companies: dict[str, Candidate] = {}
    for involved in _objects(row.get("involved_companies")):
        roles = [r for r in ("developer", "publisher") if involved.get(r)]
        company = involved.get("company")
        if not roles or not isinstance(company, dict):
            continue
        found = _candidate("company", company, " and ".join(roles).capitalize())
        if found is not None:
            companies.setdefault(found.external_id, found)
    groups = (
        ("platforms", "Platforms", "platform", [p for p in platforms if p]),
        ("companies", "Made by", "company", list(companies.values())),
    )
    return tuple(
        RelatedRecords(key=key, label=label, kind=kind, records=tuple(records))
        for key, label, kind, records in groups
        if records
    )


def _shared_ids(row: dict[str, object]) -> tuple[str, ...]:
    """The numbers other services know the game by."""
    return identifiers(
        (scheme, other.get("uid"))
        for other in _objects(row.get("external_games"))
        if (scheme := _ELSEWHERE.get(_name(other.get("external_game_source")) or ""))
    )


def _releases(row: dict[str, object]) -> tuple[RegionalRelease, ...]:
    """When the game came out, by region and platform; cancelled ones are left out."""
    found: list[RegionalRelease] = []
    for release in _objects(row.get("release_dates")):
        region = _name(release.get("release_region"), "region")
        date = _date(release.get("date"))
        if region and date and _name(release.get("status")) != "Cancelled":
            platform = _name(release.get("platform"))
            found.append(RegionalRelease(region=region, date=date, platform=platform))
    return tuple(found)


def _localisations(row: dict[str, object]) -> tuple[Localisation, ...]:
    """The titles and covers of the game's regional releases."""
    found: list[Localisation] = []
    for local in _objects(row.get("game_localizations")):
        region = _LOCALES.get(_name(local.get("region"), "identifier") or "")
        cover = _name(local.get("cover"), "image_id")
        image = cover if cover and _PICTURE_REF.fullmatch(cover) else None
        title = _text(local.get("name"))
        if region and (title or image):
            found.append(Localisation(region=region, title=title, image=image))
    return tuple(found)


def _age_ratings(value: object) -> list[str]:
    """Ratings as they are printed, "PEGI 12", from the boards in `_RATING_BOARDS`."""
    ratings: dict[str, str] = {}
    for row in _objects(value):
        board = _name(row.get("organization"))
        rating = _name(row.get("rating_category"), "rating")
        if board in _RATING_BOARDS and rating:
            ratings.setdefault(board, f"{board} {rating}")
    return [ratings[board] for board in _RATING_BOARDS if board in ratings]


def _picture_of(kind: str, row: dict[str, object]) -> str | None:
    """The name of the record's cover or logo, if it has one that can be asked for."""
    holder, prefix = {
        "game": ("cover", ""),
        "platform": ("platform_logo", _LOGO),
        "company": ("logo", _LOGO),
    }[kind]
    name = _name(row.get(holder), "image_id")
    if kind == "platform":
        name = _original_logo(row) or name
    ref = f"{prefix}{name}" if name else None
    return ref if ref and _PICTURE_REF.fullmatch(ref) else None


def _original_logo(row: dict[str, object]) -> str | None:
    """The logo of the platform's first model, where IGDB says which that is.

    It calls it "Initial version", gives it the platform's own name, or marks it
    "(original ... version)".
    """
    versions = _objects(row.get("versions"))
    plain = {"Initial version", _text(row.get("name"))}
    first = [v for v in versions if _text(v.get("name")) in plain]
    first += [v for v in versions if "(original" in str(v.get("name"))]
    logos = (_name(v.get("platform_logo"), "image_id") for v in first)
    return next((logo for logo in logos if logo), None)


def _called(row: dict[str, object], query: str) -> bool:
    """Whether the platform goes by exactly what was typed."""
    keys = ("name", "abbreviation", "alternative_name")
    return query.casefold() in {str(row.get(key, "")).casefold() for key in keys}


def _company_order(row: dict[str, object], query: str) -> tuple[bool, bool, int]:
    """The exact name first, then those with a logo, then the plainer name."""
    name = str(row.get("name", ""))
    return (name.casefold() != query.casefold(), "logo" not in row, len(name))


def _ratings(row: dict[str, object]) -> int:
    """How many have rated the game: the sign of which one a person means."""
    return whole_number(row.get("total_rating_count")) or 0


def _text(value: object) -> str | None:
    return string_or_none(value.strip() if isinstance(value, str) else value)


def _name(value: object, key: str = "name") -> str | None:
    """A text of an object IGDB expanded."""
    return _text(value.get(key)) if isinstance(value, dict) else None


def _names(value: object) -> list[str]:
    """The `name` of each object in a list, once each."""
    names = (_text(row.get("name")) for row in _objects(value))
    return list(dict.fromkeys(name for name in names if name))


def _date(value: object) -> str | None:
    """IGDB's seconds since 1970 as a date."""
    seconds = whole_number(value)
    if seconds is None:
        return None
    try:
        moment = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
    except OverflowError:
        return None
    return moment.date().isoformat()


def _page(value: object) -> str | None:
    """The game's page, only when it is on IGDB's own site."""
    address = _text(value)
    return address if address and address.startswith(f"{SITE_URL}/") else None
