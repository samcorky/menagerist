"""IGDB as an enrichment source: video games.

IGDB belongs to Twitch and is asked with the access token of the owner's own Twitch
application: the server gets one with the client ID and secret, keeps it in memory
until it is about to run out, and gets another when it is refused. Every request is a
`POST`; a query is written in IGDB's own language, Apicalypse. A game's cover may
be kept as the item's own media (`pictures_saveable`): IGDB asks users to store and
serve its data themselves.

IGDB's own order of search results puts mods and add-ons above the game they are
named for, so one larger batch is asked for and put in order of how many people have
rated each. Another edition of a game is left out.
"""

import re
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
    ProviderImage,
    ProviderInfo,
    RecordKind,
    SourceRecord,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError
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
_PICTURE_REF: Final = re.compile(r"[a-z0-9]{1,64}")
_TOKEN_HOST: Final = "id.twitch.tv"
MAX_BODY_BYTES: Final = 2_097_152
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# How many matches are read to be put in order; a search goes no deeper.
_POOL: Final = 100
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
_GAME_FIELDS: Final = f"{_SEARCH_FIELDS},genres.name"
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
    kinds=(RecordKind(key="game", label="Games"),),
    needs_api_key=True,
    pictures_saveable=True,
    attribution="Data from IGDB.com.",
    website=SITE_URL,
    field_names=FIELD_NAMES,
)


class IgdbProvider:
    """Searches IGDB and reads one game over the outbound client."""

    def __init__(
        self, http: OutboundHttp, client_id: str | None, client_secret: str | None
    ) -> None:
        """Initialise with the outbound client and the Twitch application, if set."""
        self._http = http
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
        """Return up to `limit` games matching `text`, the best known first."""
        _require_kind(kind)
        query = " ".join(_UNQUOTABLE.sub(" ", text[:MAX_TEXT]).split())
        if not query:
            return []
        rows = await self._games(
            f'search "{query}"; fields {_SEARCH_FIELDS}; '
            + f"where version_parent = null; limit {_POOL};"
        )
        ranked = sorted(rows, key=_ratings, reverse=True)
        found = [c for c in (_candidate(row) for row in ranked) if c is not None]
        start = max(offset, 0)
        return found[start : start + min(max(limit, 1), _MAX_LIMIT)]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """No game is looked up by another source's id yet."""
        del identifiers
        _require_kind(kind)
        return []

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the game `external_id`.

        Raises:
            NotFoundError: If the id is not one, or there is no such game.
            ProviderUnavailableError: If IGDB cannot be reached or read.
        """
        row = await self._game(kind, external_id)
        fields = {
            "title": _text(row.get("name")),
            "summary": _text(row.get("summary")),
            "release_date": _date(row.get("first_release_date")),
            "platforms": _names(row.get("platforms")),
            "genres": _names(row.get("genres")),
            "url": _page(row.get("url")),
        }
        return EnrichedRecord(
            external_id=external_id, kind=kind, fields=fields, image=_cover(row)
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the game `external_id` as its own page shows it.

        Raises:
            NotFoundError: If the id is not one, or there is no such game.
            ProviderUnavailableError: If IGDB cannot be reached or read.
        """
        row = await self._game(kind, external_id)
        found = _candidate(row)
        if found is None:
            raise _unreadable("game has no number or name")
        return SourceRecord(record=found, summary=_text(row.get("summary")))

    async def image(self, ref: str) -> ProviderImage:
        """Return the cover `ref` names, never sending the token.

        Raises:
            NotFoundError: If `ref` is not a picture's name, or there is none.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, _COVERS, MAX_PICTURE_BYTES)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same cover at the larger size worth keeping.

        Raises:
            NotFoundError: If `ref` is not a picture's name, or there is none.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, _LARGE_COVERS, MAX_LARGE_PICTURE_BYTES)

    async def _picture(self, ref: str, size: str, max_bytes: int) -> ProviderImage:
        """Fetch cover `ref` at `size`, never sending the token."""
        if not _PICTURE_REF.fullmatch(ref):
            raise NotFoundError("IGDB has no such picture.")
        try:
            response = await checked_get(
                self._http,
                f"{size}/{ref}.jpg",
                host=_PICTURE_HOST,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise _unavailable(exc) from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("IGDB has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def _game(self, kind: str, external_id: str) -> dict[str, object]:
        _require_kind(kind)
        msg = f"IGDB has no game '{external_id}'."
        if not _RECORD_ID.fullmatch(external_id):
            raise NotFoundError(msg)
        rows = await self._games(f"fields {_GAME_FIELDS}; where id = {external_id};")
        if not rows:
            raise NotFoundError(msg)
        return rows[0]

    async def _games(self, query: str) -> list[dict[str, object]]:
        """Ask for games, getting a new token once if the one held is refused."""
        response = await self._ask(query)
        if response.status == HTTPStatus.UNAUTHORIZED:
            self._token = None
            response = await self._ask(query)
            if response.status == HTTPStatus.UNAUTHORIZED:
                raise ProviderUnavailableError(
                    _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                )
        try:
            rows = json_array(response)
        except OutboundReplyError as exc:
            raise _unreadable("not a json array") from exc
        return [row for row in rows if isinstance(row, dict)]

    async def _ask(self, query: str) -> OutboundResponse:
        token = await self._access_token()
        try:
            return await checked_post(
                self._http,
                f"{BASE_URL}/games",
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
            raise _unavailable(exc) from exc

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
                raise ProviderUnavailableError(
                    _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                ) from exc
            raise _unavailable(exc) from exc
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


def _candidate(row: dict[str, object]) -> Candidate | None:
    """A game as a result shows it; None without a number and a name."""
    number = whole_number(row.get("id"))
    name = _text(row.get("name"))
    if number is None or name is None:
        return None
    released = _date(row.get("first_release_date"))
    kind = row.get("game_type")
    what = _text(kind.get("type")) if isinstance(kind, dict) else None
    lines = (
        released[:4] if released else None,
        # A remake, a mod or a bundle shares the name of the game itself.
        what if what != "Main Game" else None,
        ", ".join(_names(row.get("platforms"))) or None,
        shorten(row.get("summary")),
    )
    return Candidate(
        external_id=str(number),
        title=name,
        details=tuple(line for line in lines if line),
        image=_cover(row),
        url=_page(row.get("url")),
    )


def _cover(row: dict[str, object]) -> str | None:
    """The name of the game's cover picture, if it has one that can be asked for."""
    cover = row.get("cover")
    ref = _text(cover.get("image_id")) if isinstance(cover, dict) else None
    return ref if ref and _PICTURE_REF.fullmatch(ref) else None


def _ratings(row: dict[str, object]) -> int:
    """How many have rated the game: the sign of which one a person means."""
    return whole_number(row.get("total_rating_count")) or 0


def _text(value: object) -> str | None:
    return string_or_none(value.strip() if isinstance(value, str) else value)


def _names(value: object) -> list[str]:
    """The `name` of each object in a list."""
    rows = value if isinstance(value, list) else []
    names = (_text(row.get("name")) for row in rows if isinstance(row, dict))
    return [name for name in names if name]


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
