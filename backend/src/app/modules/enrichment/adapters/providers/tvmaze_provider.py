"""TVmaze as an enrichment source: series, their seasons and episodes, and people.

Its API is free and needs no key. The data is licensed CC BY-SA 4.0, so the provider
declares a credit (`ProviderInfo.attribution`) and every record carries the address of
its page at TVmaze. Its terms let pictures be linked to and kept.

Each method sends one request, since a lookup is counted once against the rate. A
lookup by an IMDb or TheTVDB number is answered with a redirect to the record.

A season is known by its series' number and its own (`169-2`), since TVmaze does not
say which series a season's own number belongs to.
"""

import re
from dataclasses import replace
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._tvmaze_parts import (
    episode_candidate,
    episode_fields,
    episode_page,
    episode_show,
    part_candidates,
    season_fields,
    season_page,
    seasons_group,
)
from app.modules.enrichment.adapters.providers._tvmaze_reply import (
    PICTURE_HOST,
    PICTURES,
    SITE,
    as_list,
    as_object,
    country,
    embedded,
    group,
    named,
    network,
    page_url,
    picture_ref,
    plain,
)
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    MAX_PICTURE_BYTES,
    picture_type,
    shorten,
    string_or_none,
    whole_number,
    without_summary,
    year_of,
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
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.record_identifiers import identifiers
from app.modules.enrichment.domain.series_parts import parse_series_part
from app.modules.enrichment.domain.source_health import SourceFailure
from app.modules.enrichment.domain.tvmaze_identifiers import parse_tvmaze_reference
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_array,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://api.tvmaze.com"
_HOST: Final = "api.tvmaze.com"
_PICTURE_REF: Final = re.compile(r"(?:w~)?[0-9]{1,8}~[0-9]{1,10}\.(?:jpg|png)")
_RECORD_ID: Final = re.compile(r"[1-9][0-9]{0,8}")
_SEASON_ID: Final = re.compile(r"([1-9][0-9]{0,8})-([1-9][0-9]{0,3})")
_PARTS_OF_A_SERIES: Final = frozenset({"season", "episode"})
_IMDB: Final = re.compile(r"tt[0-9]{7,10}")
_LINKED_RECORD: Final = re.compile(r"/(?:shows|people)/([1-9][0-9]{0,8})$")
# A long-running show's cast and crew together pass a hundred kilobytes.
MAX_BODY_BYTES: Final = 4_194_304
MAX_TEXT: Final = 200
# A lookup asks one record more than it shows, to know whether there are more.
_MAX_LIMIT: Final = 40
_CAST_LENGTH: Final = 10
_GROUP_LENGTH: Final = 20
_KNOWN_FOR_LENGTH: Final = 8
_UNREACHABLE: Final = "TVmaze could not be reached just now. Try again later."
_UNREADABLE: Final = "TVmaze sent a reply Menagerist could not read."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_HINT: Final = """\
For a season or episode, type the series' name then S2 or S2E3. \
Or paste a TVmaze link, or tvmaze: and its number."""
_INFO: Final = ProviderInfo(
    key="tvmaze",
    label="TVmaze",
    kinds=(
        RecordKind(key="tv", label="TV series"),
        RecordKind(key="season", label="TV seasons"),
        RecordKind(key="episode", label="TV episodes"),
        RecordKind(key="person", label="People"),
    ),
    pictures_saveable=True,
    attribution="TV data from TVmaze.com, licensed CC BY-SA 4.0.",
    website=SITE,
    search_hint=_HINT,
    field_names=FIELD_NAMES,
)


class TvmazeProvider:
    """Searches TVmaze and fetches one record over the outbound client."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client."""
        self._http = http.for_service(OutboundService.TVMAZE)

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """TVmaze asks for no key."""
        return False

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` for a name, or for a record's number.

        TVmaze answers a name with its ten best matches and no further pages.

        Raises:
            ProviderUnavailableError: If TVmaze cannot be reached or read.
        """
        _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        offset = max(offset, 0)
        size = min(max(limit, 1), _MAX_LIMIT)
        if kind in _PARTS_OF_A_SERIES:
            return await self._search_parts(kind, query, size=size, offset=offset)
        reference = parse_tvmaze_reference(query)
        if reference is not None:
            if offset or reference.kind not in (None, kind):
                return []
            return await self._by_number(kind, reference.id)
        part, key = ("shows", "show") if kind == "tv" else ("people", "person")
        response = await self._get(f"/search/{part}", {"q": query})
        matches = _read(json_array, response)
        found = (
            _candidate(kind, as_object(match).get(key))
            for match in matches[offset : offset + size]
        )
        return [candidate for candidate in found if candidate is not None]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the series TVmaze knows by its own, an IMDb or a TheTVDB number.

        A person is found by TVmaze's own number only. One number is asked about, the
        first of those the item has.

        Raises:
            ProviderUnavailableError: If TVmaze cannot be reached or read.
        """
        _require_kind(kind)
        known = dict(identifier.partition(":")[::2] for identifier in identifiers)
        # Nothing else states a season's number, so none is looked up.
        number = "" if kind == "season" else known.get(f"tvmaze{kind}", "")
        if _RECORD_ID.fullmatch(number):
            return await self._by_number(kind, number)
        if kind != "tv":
            return []
        imdb, tvdb = known.get("imdb", ""), known.get("tvdbtv", "")
        if _IMDB.fullmatch(imdb):
            return await self._looked_up({"imdb": imdb})
        if _RECORD_ID.fullmatch(tvdb):
            return await self._looked_up({"thetvdb": tvdb})
        return []

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with its fields named as other TV is.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If TVmaze cannot be reached or read.
        """
        _require_kind(kind)
        if kind == "season":
            show, season = await self._season(external_id)
            return EnrichedRecord(
                external_id=external_id,
                kind=kind,
                fields=season_fields(show, season),
                identifiers=(),
                image=picture_ref(season.get("image")),
            )
        if kind == "episode":
            body = await self._episode_body(external_id)
            return EnrichedRecord(
                external_id=external_id,
                kind=kind,
                fields=episode_fields(body),
                identifiers=_identifiers(kind, external_id, {}),
                image=picture_ref(body.get("image")),
            )
        body = await self._record_body(kind, external_id)
        fields = _series_fields(body) if kind == "tv" else _person_fields(body)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            identifiers=_identifiers(kind, external_id, body),
            image=picture_ref(body.get("image")),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record `external_id` and the records TVmaze links to it.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If TVmaze cannot be reached or read.
        """
        _require_kind(kind)
        if kind == "season":
            show, season = await self._season(external_id, episodes=True)
            return season_page(show, season, _candidate("tv", show))
        if kind == "episode":
            body = await self._episode_body(external_id)
            show = episode_show(body)
            return episode_page(body, _candidate("tv", show))
        body = await self._record_body(kind, external_id)
        found = _candidate(kind, body)
        if found is None:
            raise _unreadable("record has no number or name")
        groups = _series_links(body) if kind == "tv" else _person_links(body)
        summary = plain(body.get("summary"))
        return SourceRecord(
            record=replace(
                without_summary(found, summary),
                identifiers=_identifiers(kind, found.external_id, body),
            ),
            summary=summary,
            related=tuple(group for group in groups if group.records),
        )

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture `ref` at the size shown in a list.

        Raises:
            NotFoundError: If `ref` is not a picture name, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        small = "medium_landscape" if ref.startswith("w~") else "medium_portrait"
        return await self._picture(ref, small, MAX_PICTURE_BYTES)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same picture as it was uploaded, the size worth keeping.

        Raises:
            NotFoundError: If `ref` is not a picture name, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, "original_untouched", MAX_LARGE_PICTURE_BYTES)

    async def _picture(self, ref: str, size: str, max_bytes: int) -> ProviderImage:
        if not _PICTURE_REF.fullmatch(ref):
            raise NotFoundError("TVmaze has no such picture.")
        try:
            response = await checked_get(
                self._http,
                f"{PICTURES}/{size}/{ref.removeprefix('w~').replace('~', '/')}",
                host=PICTURE_HOST,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"picture {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("TVmaze has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def _search_parts(
        self, kind: str, query: str, *, size: int, offset: int
    ) -> list[Candidate]:
        """The seasons or episodes of the series the words name, or one by number.

        TVmaze searches neither by name, so the best match among its series is read
        with all of them, in one request.
        """
        wanted = parse_series_part(query)
        name = wanted.name if wanted else query
        reference = parse_tvmaze_reference(name)
        if reference is not None:
            if wanted is None and kind == "episode" and reference.kind != "tv":
                if offset or reference.kind == "person":
                    return []
                return await self._by_number(kind, reference.id)
            if reference.kind not in (None, "tv"):
                return []
        embed = {"embed": f"{kind}s"}
        if reference is None:
            response = await self._get(
                "/singlesearch/shows", {"q": name, **embed}, missing_ok=True
            )
        else:
            response = await self._get(f"/shows/{reference.id}", embed, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            return []
        show = _read(json_object, response)
        found = part_candidates(kind, show, wanted)
        return found[offset : offset + size]

    async def _season(
        self, external_id: str, *, episodes: bool = False
    ) -> tuple[dict[str, object], dict[str, object]]:
        """A series and one of its seasons, named as `series-season number`."""
        msg = f"TVmaze has no record '{external_id}'."
        found = _SEASON_ID.fullmatch(external_id)
        if found is None:
            raise NotFoundError(msg)
        number, season = found.group(1), int(found.group(2))
        embeds = {"embed[0]": "seasons"} | (
            {"embed[1]": "episodes"} if episodes else {}
        )
        response = await self._get(f"/shows/{number}", embeds, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError(msg)
        show = _read(json_object, response)
        for entry in embedded(show, "seasons"):
            if whole_number(entry.get("number")) == season:
                return show, entry
        raise NotFoundError(msg)

    async def _episode_body(self, external_id: str) -> dict[str, object]:
        """An episode with its series."""
        msg = f"TVmaze has no record '{external_id}'."
        if not _RECORD_ID.fullmatch(external_id):
            raise NotFoundError(msg)
        response = await self._get(
            f"/episodes/{external_id}", {"embed": "show"}, missing_ok=True
        )
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError(msg)
        body = _read(json_object, response)
        if episode_candidate(episode_show(body), body) is None:
            raise _unreadable("record has no number or name")
        return body

    async def _by_number(self, kind: str, number: str) -> list[Candidate]:
        """The record with this number as a list of one, or none when there is none."""
        if kind == "episode":
            try:
                body = await self._episode_body(number)
            except NotFoundError:
                return []
            episode = episode_candidate(episode_show(body), body)
            return [episode] if episode else []
        try:
            body = await self._record_body(kind, number, embed=False)
        except NotFoundError:
            return []
        found = _candidate(kind, body)
        return [found] if found else []

    async def _looked_up(self, wanted: Mapping[str, str]) -> list[Candidate]:
        """The series another database's number names, or none."""
        response = await self._get("/lookup/shows", wanted, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            return []
        body = _read(json_object, response)
        found = _candidate("tv", body)
        if found is None:
            return []
        return [replace(found, identifiers=_identifiers("tv", found.external_id, body))]

    async def _record_body(
        self, kind: str, external_id: str, *, embed: bool = True
    ) -> dict[str, object]:
        msg = f"TVmaze has no record '{external_id}'."
        if not _RECORD_ID.fullmatch(external_id):
            raise NotFoundError(msg)
        part = "shows" if kind == "tv" else "people"
        wanted = ("seasons", "cast", "crew") if kind == "tv" else ("castcredits",)
        # Numbered, as parameters cannot repeat; a query left in the address is lost.
        embeds = {f"embed[{n}]": name for n, name in enumerate(wanted)} if embed else {}
        response = await self._get(
            f"/{part}/{external_id}", embeds or None, missing_ok=True
        )
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError(msg)
        return _read(json_object, response)

    async def _get(
        self,
        path: str,
        params: Mapping[str, str | int] | None,
        *,
        missing_ok: bool = False,
    ) -> OutboundResponse:
        """Get `path`, refusing a reply that is not a success."""
        try:
            return await checked_get(
                self._http,
                f"{BASE_URL}{path}",
                host=_HOST,
                headers={"Accept": "application/json"},
                params=params,
                max_bytes=MAX_BODY_BYTES,
                also_return=(HTTPStatus.NOT_FOUND,) if missing_ok else (),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"get {path}") from exc


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "tvmaze request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after,
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("tvmaze reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"TVmaze does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _read[T](reader: Callable[[OutboundResponse], T], response: OutboundResponse) -> T:
    """Parse a reply with `reader`, or say it could not be read."""
    try:
        return reader(response)
    except OutboundReplyError as exc:
        raise _unreadable("not the json expected") from exc


def _candidate(kind: str, doc: object) -> Candidate | None:
    """A search result, or a record read by its number, as a candidate."""
    body = as_object(doc)
    number = whole_number(body.get("id"))
    title = string_or_none(body.get("name"))
    if number is None or number <= 0 or title is None:
        return None
    lines: tuple[str | None, ...]
    if kind == "tv":
        year = year_of(body.get("premiered"))
        facts = [str(year) if year else None, named(network(body))]
        lines = (
            " · ".join(f for f in facts if f) or None,
            shorten(plain(body.get("summary"))),
        )
    else:
        born = year_of(body.get("birthday"))
        facts = [f"born {born}" if born else None, country(body)]
        lines = (" · ".join(f for f in facts if f) or None,)
    return Candidate(
        external_id=str(number),
        title=title,
        details=tuple(line for line in lines if line),
        image=picture_ref(body.get("image")),
        url=page_url(kind, number),
        identifiers=identifiers([(f"tvmaze{kind}", str(number))]),
    )


def _identifiers(kind: str, number: str, body: Mapping[str, object]) -> tuple[str, ...]:
    externals = as_object(body.get("externals"))
    tvdb = whole_number(externals.get("thetvdb"))
    return identifiers(
        [
            (f"tvmaze{kind}", number),
            ("imdb", string_or_none(externals.get("imdb"))),
            ("tvdbtv", str(tvdb) if tvdb else None),
        ]
    )


def _series_fields(body: dict[str, object]) -> dict[str, object]:
    shown_on = network(body)
    seasons = embedded(body, "seasons")
    cast = (named(entry.get("person")) for entry in embedded(body, "cast"))
    runtime = whole_number(body.get("averageRuntime")) or whole_number(
        body.get("runtime")
    )
    return {
        "url": page_url("tv", whole_number(body.get("id"))),
        "name": string_or_none(body.get("name")) or "",
        "overview": plain(body.get("summary")),
        "first_air_date": string_or_none(body.get("premiered")),
        "first_air_year": year_of(body.get("premiered")),
        "last_air_date": string_or_none(body.get("ended")),
        "number_of_seasons": len(seasons) or None,
        "episode_run_time": runtime,
        "genres": [g for g in as_list(body.get("genres")) if isinstance(g, str) and g],
        "creators": [
            name
            for entry in embedded(body, "crew")
            if entry.get("type") == "Creator" and (name := named(entry.get("person")))
        ],
        "cast": list(dict.fromkeys(name for name in cast if name))[:_CAST_LENGTH],
        "networks": [name] if (name := named(shown_on)) else [],
        "origin_country": [c] if (c := country(shown_on)) else [],
        "original_language": string_or_none(body.get("language")),
        "status": string_or_none(body.get("status")),
        "imdb_id": string_or_none(as_object(body.get("externals")).get("imdb")),
        "homepage": string_or_none(body.get("officialSite")),
    }


def _person_fields(body: dict[str, object]) -> dict[str, object]:
    shows = (
        named(as_object(entry.get("_links")).get("show"))
        for entry in embedded(body, "castcredits")
        if not entry.get("self")
    )
    return {
        "url": page_url("person", whole_number(body.get("id"))),
        "name": string_or_none(body.get("name")) or "",
        "birthday": string_or_none(body.get("birthday")),
        "deathday": string_or_none(body.get("deathday")),
        "gender": string_or_none(body.get("gender")),
        "country": country(body),
        "known_for": list(dict.fromkeys(s for s in shows if s))[:_KNOWN_FOR_LENGTH],
    }


def _linked(kind: str, link: object, detail: str | None = None) -> Candidate | None:
    """A record named in a link or an entry, with what it was to the other one."""
    entry = as_object(link)
    address = string_or_none(entry.get("href"))
    found = _LINKED_RECORD.search(address) if address else None
    number = found.group(1) if found else None
    candidate = _candidate(kind, {**entry, "id": int(number)} if number else entry)
    if candidate is None or detail is None:
        return candidate
    return replace(candidate, details=(detail, *candidate.details), link_detail=detail)


def _series_links(body: dict[str, object]) -> list[RelatedRecords]:
    creators = [
        _linked("person", entry.get("person"))
        for entry in embedded(body, "crew")
        if entry.get("type") == "Creator"
    ]
    cast = [
        _linked("person", entry.get("person"), named(entry.get("character")))
        for entry in embedded(body, "cast")
    ]
    return [
        group("creators", "Created by", "person", creators, length=_GROUP_LENGTH),
        group("cast", "Cast", "person", cast, length=_GROUP_LENGTH),
        seasons_group(body),
    ]


def _person_links(body: dict[str, object]) -> list[RelatedRecords]:
    roles = []
    for entry in embedded(body, "castcredits"):
        links = as_object(entry.get("_links"))
        roles.append(_linked("tv", links.get("show"), named(links.get("character"))))
    return [group("roles", "Acted in", "tv", roles, length=_GROUP_LENGTH)]
