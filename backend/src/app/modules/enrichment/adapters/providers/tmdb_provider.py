"""TMDB as an enrichment source: films, television, people and film collections.

Uses TMDB's version 3 API with the owner's own "API Read Access Token", sent as a bearer
token and never logged. TMDB's terms allow personal, non-commercial use only and ask for
a credit line wherever its data shows, so the provider declares one (`ProviderInfo
.attribution`). Pictures are served live through `image`: a result's poster is read
when shown, and a fetched record carries no picture address. Whether one may be saved
as an item's own media is `ProviderInfo.pictures_saveable`, which TMDB declares.

A search also finds a record by its number: a pasted themoviedb.org address, `tmdb:603`
or a bare `603` (see `tmdb_identifiers`), so a person who knows the record skips the
list.
"""

import re
from dataclasses import replace
from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._tmdb_parts import (
    PICTURE_REF,
    SITE,
    episode_candidate,
    episode_fields,
    episode_of,
    episodes_of,
    part_candidates,
    part_page,
    picture_ref,
    season_candidate,
    season_fields,
    season_of,
    seasons_group,
)
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    MAX_PICTURE_BYTES,
    picture_type,
    shorten,
    string_or_none,
    strings,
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
from app.modules.enrichment.domain.tmdb_identifiers import (
    parse_tmdb_part_address,
    parse_tmdb_reference,
)
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://api.themoviedb.org/3"
_HOST: Final = "api.themoviedb.org"
# Posters and profile photos at a width that suits a result row; TMDB documents this
# base address and its sizes, and serves them without the token.
_PICTURE_URL: Final = "https://image.tmdb.org/t/p/w185/{ref}"
# The size kept as a person's own: sharp at the width of the cover on an item page.
_LARGE_PICTURE_URL: Final = "https://image.tmdb.org/t/p/w780/{ref}"
_PICTURE_HOST: Final = "image.tmdb.org"
_RECORD_ID: Final = re.compile(r"[1-9][0-9]{0,8}")
_SEASON_ID: Final = re.compile(r"([1-9][0-9]{0,8})-([0-9]{1,4})")
_EPISODE_ID: Final = re.compile(r"([1-9][0-9]{0,8})-([0-9]{1,4})-([1-9][0-9]{0,3})")
_PARTS_OF_A_SERIES: Final = frozenset({"season", "episode"})
# A long-running series' whole-run cast alone can pass a megabyte.
MAX_BODY_BYTES: Final = 4_194_304
MAX_TEXT: Final = 200
# A lookup asks one record more than it shows, to know whether there are more.
_MAX_LIMIT: Final = 40
# TMDB answers a search 20 records a page.
_PAGE_SIZE: Final = 20
_LANGUAGE: Final = "en-GB"
_CAST_LENGTH: Final = 10
_KNOWN_FOR_LENGTH: Final = 8
_UNREACHABLE: Final = "TMDB could not be reached just now. Try again later."
_UNREADABLE: Final = "TMDB sent a reply Menagerist could not read."
_NO_TOKEN: Final = (
    "TMDB has no access token on this server. An administrator needs to set one."
)
_BAD_TOKEN: Final = "TMDB did not accept the access token set on this server."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_HINT: Final = """\
For a season or episode, type the series' name then S2 or S2E3. \
Or paste a TMDB link, or tmdb: and its number, to go straight to it."""
_INFO: Final = ProviderInfo(
    key="tmdb",
    label="TMDB",
    kinds=(
        RecordKind(key="movie", label="Films"),
        RecordKind(key="tv", label="TV series"),
        RecordKind(key="season", label="TV seasons"),
        RecordKind(key="episode", label="TV episodes"),
        RecordKind(key="person", label="People"),
        # Not "Collections": that is what a group of a person's own items is called.
        RecordKind(key="collection", label="Film collections"),
    ),
    needs_api_key=True,
    # Its terms treat a picture as any other content: the six-month limit on keeping it
    # is the risk already accepted for the text values a person applies (DECISIONS.md).
    pictures_saveable=True,
    # Its terms (1.C) forbid caching "any information" for longer than six months, so
    # values kept to show what it knows go after that unless it is asked again.
    keep_values_for=timedelta(days=180),
    attribution=(
        "This application uses TMDB and the TMDB APIs but is not endorsed, "
        + "certified, or otherwise approved by TMDB."
    ),
    website="https://www.themoviedb.org",
    search_hint=_HINT,
    field_names=FIELD_NAMES,
)
# What a kind's records call their title and date, in TMDB's own words.
_TITLE_KEYS: Final = {
    "movie": ("title", "original_title", "release_date"),
    "tv": ("name", "original_name", "first_air_date"),
    "person": ("name", "original_name", ""),
    "collection": ("name", "original_name", ""),
}
_PICTURE_KEYS: Final = {
    "movie": "poster_path",
    "tv": "poster_path",
    "person": "profile_path",
    "collection": "poster_path",
}
_EXTRA: Final = {
    "movie": "credits,external_ids",
    "tv": "credits,aggregate_credits,external_ids",
    "person": "combined_credits,external_ids",
    "collection": "",
}


class TmdbProvider:
    """Searches TMDB and fetches one record over the outbound client."""

    def __init__(self, http: OutboundHttp, token: str | None) -> None:
        """Initialise with the outbound client and the owner's access token, if set."""
        self._http = http.for_service(OutboundService.TMDB)
        self._token = token

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """Whether a key is set."""
        return bool(self._token)

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` for a name, or for a record's number.

        A pasted address, `tmdb:603` or `movie/603` finds that one record. A bare
        number is looked up as a record number and also searched as a title. `offset`
        skips that many of the name's matches; the record a number names comes only
        before the first.
        """
        _require_kind(kind)
        query = text.strip()
        if not query:
            return []
        if kind in _PARTS_OF_A_SERIES:
            found = await self._search_parts(kind, query)
            start = max(offset, 0)
            return found[start : start + min(max(limit, 1), _MAX_LIMIT)]
        reference = parse_tmdb_reference(query)
        if reference is not None and reference.kind not in (None, kind):
            # TMDB numbers films, series and people separately: this is another kind.
            return []
        offset = max(offset, 0)
        first = reference is not None and offset == 0
        direct = (
            await self._by_number(kind, reference.id) if first and reference else []
        )
        if reference is not None and reference.exact:
            return direct
        found = await self._by_name(kind, query[:MAX_TEXT], limit, offset)
        known = {candidate.external_id for candidate in direct}
        return (
            direct
            + [candidate for candidate in found if candidate.external_id not in known]
        )[: min(max(limit, 1), _MAX_LIMIT)]

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with its credits.

        Raises:
            NotFoundError: If the id is not a record number, or there is no such record.
            ProviderUnavailableError: If TMDB cannot be reached or read.
        """
        _require_kind(kind)
        if kind in _PARTS_OF_A_SERIES:
            return await self._fetch_part(kind, external_id)
        body = await self._record_body(kind, external_id)
        fields = _fields(kind, body)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            identifiers=identifiers(
                [
                    ("imdb", fields.get("imdb_id")),
                    ("wikidata", _external_id(body, "wikidata_id")),
                    (f"tmdb{kind}", external_id),
                ]
            ),
            image=picture_ref(body.get(_PICTURE_KEYS[kind])),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record `external_id` and the records TMDB links to it.

        One request, like `fetch`: a film's or series' credits, a person's roles, a
        collection's films and the collection a film is part of all come with it.

        Raises:
            NotFoundError: If the id is not a record number, or there is no such record.
            ProviderUnavailableError: If TMDB cannot be reached or read.
        """
        _require_kind(kind)
        if kind in _PARTS_OF_A_SERIES:
            return await self._part_record(kind, external_id)
        body = await self._record_body(kind, external_id)
        found = _candidate(kind, body)
        if found is None:
            raise _unreadable("record has no number or title")
        shared = identifiers(
            [
                ("imdb", string_or_none(body.get("imdb_id"))),
                ("imdb", _external_id(body, "imdb_id")),
                ("wikidata", _external_id(body, "wikidata_id")),
                (f"tmdb{kind}", found.external_id),
            ]
        )
        summary_key = "biography" if kind == "person" else "overview"
        summary = string_or_none(body.get(summary_key))
        return SourceRecord(
            record=replace(without_summary(found, summary), identifiers=shared),
            summary=summary,
            related=tuple(group for group in _related(kind, body) if group.records),
        )

    async def _search_parts(self, kind: str, query: str) -> list[Candidate]:
        """The seasons or episodes of the series the words or a pasted address name.

        TMDB searches neither by name: the best match among its series is taken, and
        with no season number its first season's episodes are listed.
        """
        season: int | None
        episode: int | None
        address = parse_tmdb_part_address(query)
        if address is not None:
            series, season, episode = address
        else:
            wanted = parse_series_part(query)
            name = wanted.name if wanted else query
            season = wanted.season if wanted else None
            episode = wanted.episode if wanted else None
            reference = parse_tmdb_reference(name)
            if reference is not None and reference.exact:
                if reference.kind not in (None, "tv"):
                    return []
                series = reference.id
            else:
                matches = await self._by_name("tv", name[:MAX_TEXT], 1, 0)
                if not matches:
                    return []
                series = matches[0].external_id
        number = None
        if kind == "episode":
            number = 1 if season is None else season
        show = await self._show(series, number)
        return [] if show is None else part_candidates(kind, show, season, episode)

    async def _show(self, series: str, season: int | None) -> dict[str, object] | None:
        """A series, with season `season` if one is wanted; None when there is none."""
        params: dict[str, str | int] = {"language": _LANGUAGE}
        if season is not None:
            params["append_to_response"] = f"season/{season}"
        response = await self._get(f"/tv/{series}", params, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            return None
        return _body(response)

    async def _read_part(
        self, kind: str, external_id: str
    ) -> tuple[dict[str, object], dict[str, object]]:
        """A series, and the season or episode of it that `external_id` names."""
        msg = f"TMDB has no {kind} '{external_id}'."
        pattern = _SEASON_ID if kind == "season" else _EPISODE_ID
        found = pattern.fullmatch(external_id)
        if found is None:
            raise NotFoundError(msg)
        season = int(found.group(2))
        show = await self._show(found.group(1), season)
        if show is None:
            raise NotFoundError(msg)
        part = (
            season_of(show, season)
            if kind == "season"
            else episode_of(show, season, int(found.group(3)))
        )
        if part is None:
            raise NotFoundError(msg)
        return show, part

    async def _fetch_part(self, kind: str, external_id: str) -> EnrichedRecord:
        show, part = await self._read_part(kind, external_id)
        if kind == "season":
            fields = season_fields(show, part)
            image = part.get("poster_path")
        else:
            fields = episode_fields(show, part)
            image = part.get("still_path")
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            identifiers=(),
            image=picture_ref(image),
        )

    async def _part_record(self, kind: str, external_id: str) -> SourceRecord:
        show, part = await self._read_part(kind, external_id)
        make = season_candidate if kind == "season" else episode_candidate
        found = make(show, part)
        if found is None:
            raise _unreadable("record has no number or title")
        series: list[object] = [_candidate("tv", show)]
        groups = [("series", "Series", "tv", series)]
        if kind == "season":
            number = whole_number(part.get("season_number")) or 0
            episodes: list[object] = [
                episode_candidate(show, e) for e in episodes_of(show, number)
            ]
            groups.append(("episodes", "Episodes", "episode", episodes))
        else:
            in_season = whole_number(part.get("season_number"))
            own = None if in_season is None else season_of(show, in_season)
            seasons: list[object] = [season_candidate(show, own) if own else None]
            groups.append(("season", "Season", "season", seasons))
        return part_page(found, part.get("overview"), groups)

    async def _record_body(self, kind: str, external_id: str) -> dict[str, object]:
        if not _RECORD_ID.fullmatch(external_id):
            msg = f"TMDB has no {kind} '{external_id}'."
            raise NotFoundError(msg)
        params: dict[str, str | int] = {"language": _LANGUAGE}
        if _EXTRA[kind]:
            params["append_to_response"] = _EXTRA[kind]
        response = await self._get(f"/{kind}/{external_id}", params, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            msg = f"TMDB has no {kind} '{external_id}'."
            raise NotFoundError(msg)
        return _body(response)

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the record of `kind` TMDB knows by its own number, or by IMDb id.

        Raises:
            ProviderUnavailableError: If TMDB cannot be reached or read.
        """
        _require_kind(kind)
        # TMDB looks no season or episode up by a number of its own.
        if kind == "collection" or kind in _PARTS_OF_A_SERIES:
            return []
        known = dict(identifier.partition(":")[::2] for identifier in identifiers)
        number = known.get(f"tmdb{kind}", "")
        if _RECORD_ID.fullmatch(number) and (
            own := await self._by_number(kind, number)
        ):
            return own
        imdb = known.get("imdb", "")
        if not imdb.startswith("nm" if kind == "person" else "tt"):
            return []
        response = await self._get(
            f"/find/{imdb}", {"external_source": "imdb_id", "language": _LANGUAGE}
        )
        results = _body(response).get(f"{kind}_results")
        docs = results if isinstance(results, list) else []
        found = (_candidate(kind, doc) for doc in docs)
        return [
            replace(c, identifiers=(f"imdb:{imdb}", *c.identifiers))
            for c in found
            if c is not None
        ]

    async def image(self, ref: str) -> ProviderImage:
        """Return the poster or photo whose file name is `ref`.

        Raises:
            NotFoundError: If `ref` is not a picture name, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, _PICTURE_URL, MAX_PICTURE_BYTES)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same poster or photo at the larger size worth keeping.

        Raises:
            NotFoundError: If `ref` is not a picture name, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, _LARGE_PICTURE_URL, MAX_LARGE_PICTURE_BYTES)

    async def _picture(self, ref: str, url: str, max_bytes: int) -> ProviderImage:
        """Fetch picture `ref` from `url`, never sending the token."""
        if not PICTURE_REF.fullmatch(ref):
            raise NotFoundError("TMDB has no such picture.")
        try:
            response = await checked_get(
                self._http,
                url.format(ref=ref),
                host=_PICTURE_HOST,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"picture {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("TMDB has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def _by_number(self, kind: str, number: str) -> list[Candidate]:
        """The record with this number as a list of one, or none when there is none."""
        response = await self._get(
            f"/{kind}/{number}", {"language": _LANGUAGE}, missing_ok=True
        )
        if response.status == HTTPStatus.NOT_FOUND:
            return []
        candidate = _candidate(kind, _body(response))
        return [candidate] if candidate else []

    async def _by_name(
        self, kind: str, query: str, limit: int, offset: int
    ) -> list[Candidate]:
        """The records whose name matches `query`, best first, from `offset` on.

        TMDB pages its answer, so the pages that hold the window are read in turn,
        stopping early at a page that is not full.
        """
        size = min(max(limit, 1), _MAX_LIMIT)
        first_page = offset // _PAGE_SIZE + 1
        last_page = (offset + size - 1) // _PAGE_SIZE + 1
        docs: list[object] = []
        for page in range(first_page, last_page + 1):
            response = await self._get(
                f"/search/{kind}",
                {
                    "query": query,
                    "include_adult": "false",
                    "language": _LANGUAGE,
                    "page": page,
                },
            )
            results = _body(response).get("results")
            listed = results if isinstance(results, list) else []
            docs.extend(listed)
            if len(listed) < _PAGE_SIZE:
                break
        start = offset - (first_page - 1) * _PAGE_SIZE
        found = (_candidate(kind, doc) for doc in docs[start : start + size])
        return [c for c in found if c is not None]

    async def _get(
        self,
        path: str,
        params: Mapping[str, str | int],
        *,
        missing_ok: bool = False,
    ) -> OutboundResponse:
        """Get `path` with the access token, refusing a reply that is not a success."""
        if not self._token:
            raise ProviderUnavailableError(_NO_TOKEN, failure=SourceFailure.KEY_MISSING)
        try:
            return await checked_get(
                self._http,
                f"{BASE_URL}{path}",
                host=_HOST,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                },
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
        "tmdb request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    if exc.status == HTTPStatus.UNAUTHORIZED:
        return ProviderUnavailableError(_BAD_TOKEN, failure=SourceFailure.KEY_REJECTED)
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after,
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("tmdb reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"TMDB does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _body(response: OutboundResponse) -> dict[str, object]:
    """Parse a reply as a JSON object, or say it could not be read."""
    try:
        return json_object(response)
    except OutboundReplyError as exc:
        raise _unreadable("not a json object") from exc


def _place(value: object) -> dict[str, str] | None:
    """A place TMDB names without saying where it is."""
    name = string_or_none(value)
    return None if name is None else {"label": name}


def _names(value: object) -> list[str]:
    """The `name` of each object in a list."""
    if not isinstance(value, list):
        return []
    return [
        name
        for item in value
        if isinstance(item, dict) and (name := string_or_none(item.get("name")))
    ]


def _candidate(kind: str, doc: object) -> Candidate | None:
    """A search result, or a record read by its number, as a candidate."""
    if not isinstance(doc, dict):
        return None
    number = whole_number(doc.get("id"))
    title_key, original_key, date_key = _TITLE_KEYS[kind]
    title = string_or_none(doc.get(title_key))
    if number is None or number <= 0 or title is None:
        return None
    if kind == "person":
        lines = (
            string_or_none(doc.get("known_for_department")),
            _known_for_line(doc.get("known_for")),
        )
    else:
        original = string_or_none(doc.get(original_key))
        year = year_of(doc.get(date_key))
        facts = [str(year)] if year else []
        if original and original != title:
            facts.append(original)
        lines = (" · ".join(facts) or None, shorten(doc.get("overview")))
    return Candidate(
        external_id=str(number),
        title=title,
        details=tuple(line for line in lines if line),
        image=picture_ref(doc.get(_PICTURE_KEYS[kind])),
        url=f"{SITE}/{kind}/{number}",
        identifiers=identifiers([(f"tmdb{kind}", str(number))]),
    )


def _known_for_line(value: object) -> str | None:
    """`Known for A, B, C` from a person's best-known films and series."""
    if not isinstance(value, list):
        return None
    titles = [
        title
        for item in value
        if isinstance(item, dict)
        and (title := string_or_none(item.get("title") or item.get("name")))
    ]
    return f"Known for {', '.join(titles[:3])}" if titles else None


def _fields(kind: str, doc: dict[str, object]) -> dict[str, object]:
    """TMDB's own field names for a record; missing data is an empty list or None."""
    number = whole_number(doc.get("id"))
    fields: dict[str, object] = {"url": f"{SITE}/{kind}/{number}"}
    if kind == "movie":
        fields |= _movie_fields(doc)
    elif kind == "tv":
        fields |= _series_fields(doc)
    elif kind == "collection":
        fields |= _collection_fields(doc)
    else:
        fields |= _person_fields(doc)
    return fields


def _cast_entries(doc: dict[str, object]) -> list[dict[str, object]]:
    """The cast in billing order, from the whole run of a series where TMDB has it.

    A series' plain `credits` are its latest season's, so a long-running show shows a
    handful. `aggregate_credits` list everyone across every season, each with the parts
    played; one such part is named `character`, the most played first, so a film's and a
    series' entries read alike.
    """
    whole = _list(_object(doc.get("aggregate_credits")).get("cast"))
    if whole:
        entries = [_with_character(entry) for entry in whole]
    else:
        entries = _list(_object(doc.get("credits")).get("cast"))
    return sorted(entries, key=lambda c: whole_number(c.get("order")) or 0)


def _with_character(entry: dict[str, object]) -> dict[str, object]:
    """A whole-run cast entry with its parts joined as the `character` it played."""
    roles = sorted(
        _list(entry.get("roles")),
        key=lambda role: -(whole_number(role.get("episode_count")) or 0),
    )
    parts = list(
        dict.fromkeys(c for r in roles if (c := string_or_none(r.get("character"))))
    )
    return {**entry, "character": ", ".join(parts)} if parts else entry


def _credits(doc: dict[str, object]) -> tuple[list[str], list[str]]:
    """The cast's names in billing order, and the directors."""
    credits_ = doc.get("credits")
    credits_ = credits_ if isinstance(credits_, dict) else {}
    ordered = _cast_entries(doc)
    crew = credits_.get("crew")
    directors = [
        name
        for member in (crew if isinstance(crew, list) else [])
        if isinstance(member, dict)
        and member.get("job") == "Director"
        and (name := string_or_none(member.get("name")))
    ]
    return _names(ordered)[:_CAST_LENGTH], list(dict.fromkeys(directors))


def _movie_fields(doc: dict[str, object]) -> dict[str, object]:
    cast, directors = _credits(doc)
    runtime = whole_number(doc.get("runtime"))
    return {
        "title": string_or_none(doc.get("title")) or "",
        "original_title": string_or_none(doc.get("original_title")),
        "tagline": string_or_none(doc.get("tagline")),
        "overview": string_or_none(doc.get("overview")),
        "release_date": string_or_none(doc.get("release_date")),
        "release_year": year_of(doc.get("release_date")),
        "runtime": runtime if runtime else None,
        "genres": _names(doc.get("genres")),
        "directors": directors,
        "cast": cast,
        "production_countries": _names(doc.get("production_countries")),
        "original_language": string_or_none(doc.get("original_language")),
        "status": string_or_none(doc.get("status")),
        "imdb_id": string_or_none(doc.get("imdb_id")),
        "homepage": string_or_none(doc.get("homepage")),
    }


def _series_fields(doc: dict[str, object]) -> dict[str, object]:
    cast, _directors = _credits(doc)
    lengths = doc.get("episode_run_time")
    external = doc.get("external_ids")
    return {
        "name": string_or_none(doc.get("name")) or "",
        "original_name": string_or_none(doc.get("original_name")),
        "tagline": string_or_none(doc.get("tagline")),
        "overview": string_or_none(doc.get("overview")),
        "first_air_date": string_or_none(doc.get("first_air_date")),
        "first_air_year": year_of(doc.get("first_air_date")),
        "last_air_date": string_or_none(doc.get("last_air_date")),
        "number_of_seasons": whole_number(doc.get("number_of_seasons")),
        "number_of_episodes": whole_number(doc.get("number_of_episodes")),
        "episode_run_time": whole_number(lengths[0])
        if isinstance(lengths, list) and lengths
        else None,
        "genres": _names(doc.get("genres")),
        "creators": _names(doc.get("created_by")),
        "cast": cast,
        "networks": _names(doc.get("networks")),
        "origin_country": strings(doc.get("origin_country")),
        "original_language": string_or_none(doc.get("original_language")),
        "status": string_or_none(doc.get("status")),
        "imdb_id": string_or_none(external.get("imdb_id"))
        if isinstance(external, dict)
        else None,
        "homepage": string_or_none(doc.get("homepage")),
    }


def _external_id(doc: dict[str, object], name: str) -> str | None:
    """The record's number in another database, from `external_ids`."""
    external = doc.get("external_ids")
    value = external.get(name) if isinstance(external, dict) else None
    return string_or_none(value)


def _collection_fields(doc: dict[str, object]) -> dict[str, object]:
    """A film collection: its overview and its films, in the order they came out."""
    listed = doc.get("parts")
    parts = [
        p for p in (listed if isinstance(listed, list) else []) if isinstance(p, dict)
    ]
    # A film with no date is last: it is usually one not yet released.
    parts.sort(key=lambda p: string_or_none(p.get("release_date")) or "9999")
    titles = [t for p in parts if (t := string_or_none(p.get("title")))]
    years = [y for p in parts if (y := year_of(p.get("release_date"))) is not None]
    return {
        "name": string_or_none(doc.get("name")) or "",
        "original_name": string_or_none(doc.get("original_name")),
        "overview": string_or_none(doc.get("overview")),
        "parts": titles,
        "part_count": len(titles),
        "first_release_year": min(years, default=None),
        "last_release_year": max(years, default=None),
    }


def _person_fields(doc: dict[str, object]) -> dict[str, object]:
    return {
        "name": string_or_none(doc.get("name")) or "",
        "also_known_as": strings(doc.get("also_known_as"))[:5],
        "biography": string_or_none(doc.get("biography")),
        "birthday": string_or_none(doc.get("birthday")),
        "deathday": string_or_none(doc.get("deathday")),
        "place_of_birth": _place(doc.get("place_of_birth")),
        "known_for_department": string_or_none(doc.get("known_for_department")),
        "known_for": _best_known(doc.get("combined_credits")),
        "imdb_id": string_or_none(doc.get("imdb_id")) or _external_id(doc, "imdb_id"),
        "wikidata_id": _external_id(doc, "wikidata_id"),
        "homepage": string_or_none(doc.get("homepage")),
    }


def _votes(credit: dict[str, object]) -> int:
    return whole_number(credit.get("vote_count")) or 0


def _played_themselves(credit: dict[str, object]) -> bool:
    """Whether a credit is a person appearing as themselves, as on a talk show."""
    role = string_or_none(credit.get("character")) or ""
    return role.lower().startswith("self")


def _best_known(credits_: object) -> list[str]:
    """The titles a person's roles are best known by, most voted for first.

    Appearances as themselves are left out: they are talk shows and awards, not what
    the person is known for.
    """
    cast = credits_.get("cast") if isinstance(credits_, dict) else None
    entries = [c for c in cast if isinstance(c, dict)] if isinstance(cast, list) else []
    roles = sorted(
        (c for c in entries if not _played_themselves(c)), key=_votes, reverse=True
    )
    titles = (string_or_none(c.get("title") or c.get("name")) for c in roles)
    return list(dict.fromkeys(t for t in titles if t))[:_KNOWN_FOR_LENGTH]


def _related(kind: str, doc: dict[str, object]) -> list[RelatedRecords]:
    """The groups of records TMDB states are linked to this one."""
    if kind == "movie":
        crew = _list(_object(doc.get("credits")).get("crew"))
        return [
            _people("directors", "Directed by", crew, jobs=_DIRECTING),
            _people("writers", "Written by", crew, jobs=_WRITING),
            _cast(doc),
            _part_of(doc.get("belongs_to_collection")),
        ]
    if kind == "tv":
        return [
            _people("creators", "Created by", _list(doc.get("created_by"))),
            _cast(doc),
            seasons_group(doc),
        ]
    if kind == "collection":
        parts = _list(doc.get("parts"))
        parts.sort(key=lambda p: string_or_none(p.get("release_date")) or "9999")
        films = (_candidate("movie", part) for part in parts)
        return [
            RelatedRecords(
                key="films",
                label="Films",
                kind="movie",
                records=tuple(f for f in films if f is not None),
            )
        ]
    credits_ = _object(doc.get("combined_credits"))
    return [
        _roles("films", "Films", "movie", credits_),
        _roles("series", "TV series", "tv", credits_),
    ]


_DIRECTING: Final = frozenset({"Director"})
_WRITING: Final = frozenset({"Screenplay", "Novel", "Writer", "Story", "Author"})
# How many records a group shows: a page of the best, not a whole filmography.
_GROUP_LENGTH: Final = 20
# A person's films or series are a filmography, not a taste of it: the whole of it is
# listed (the page shows the first few, the rest on request), up to what a page carries.
_CREDITS_LENGTH: Final = 500


def _object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[dict[str, object]]:
    """The objects in a list TMDB gives, skipping anything else."""
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _person(entry: dict[str, object], roles: list[str]) -> Candidate | None:
    """A person in a credit, with the parts or jobs they had."""
    number = whole_number(entry.get("id"))
    name = string_or_none(entry.get("name"))
    if number is None or number <= 0 or name is None:
        return None
    role = ", ".join(dict.fromkeys(r for r in roles if r))
    return Candidate(
        external_id=str(number),
        title=name,
        details=(role,) if role else (),
        image=picture_ref(entry.get("profile_path")),
        url=f"{SITE}/person/{number}",
        identifiers=identifiers([("tmdbperson", str(number))]),
        link_detail=role or None,
    )


def _people(
    key: str,
    label: str,
    entries: list[dict[str, object]],
    *,
    jobs: frozenset[str] | None = None,
) -> RelatedRecords:
    """The people in a list of credits, once each with every job, in TMDB's order."""
    jobs_by_id: dict[object, list[str]] = {}
    first: dict[object, dict[str, object]] = {}
    for entry in entries:
        job = string_or_none(entry.get("job"))
        if jobs is not None and job not in jobs:
            continue
        number = entry.get("id")
        first.setdefault(number, entry)
        # A director's job goes without saying under "Directed by".
        shown = job if job and job not in _DIRECTING else None
        jobs_by_id.setdefault(number, []).append(shown or "")
    people = (_person(entry, jobs_by_id[n]) for n, entry in first.items())
    return RelatedRecords(
        key=key,
        label=label,
        kind="person",
        records=tuple(p for p in people if p is not None)[:_GROUP_LENGTH],
    )


def _cast(doc: dict[str, object]) -> RelatedRecords:
    """A film's or series' cast in billing order, with the parts they play."""
    cast = _cast_entries(doc)
    people = (_person(c, [string_or_none(c.get("character")) or ""]) for c in cast)
    return RelatedRecords(
        key="cast",
        label="Cast",
        kind="person",
        records=tuple(p for p in people if p is not None)[:_GROUP_LENGTH],
    )


def _part_of(value: object) -> RelatedRecords:
    """The collection a film belongs to, as a group of one (or none)."""
    found = _candidate("collection", value) if isinstance(value, dict) else None
    return RelatedRecords(
        key="collection",
        label="Part of",
        kind="collection",
        records=(found,) if found else (),
    )


def _roles(
    key: str, label: str, kind: str, credits_: dict[str, object]
) -> RelatedRecords:
    """A person's films or series, most voted for first, one entry a title.

    A part played comes before a crew job on the same title, and appearances as
    themselves (talk shows, award nights) are left out.
    """
    media = "movie" if kind == "movie" else "tv"
    cast = [
        c
        for c in _list(credits_.get("cast"))
        if c.get("media_type") == media and not _played_themselves(c)
    ]
    crew = [c for c in _list(credits_.get("crew")) if c.get("media_type") == media]
    roles: dict[int, list[str]] = {}
    works: dict[int, dict[str, object]] = {}
    for credit, role in [(c, c.get("character")) for c in cast] + [
        (c, c.get("job")) for c in crew
    ]:
        number = whole_number(credit.get("id"))
        if number is None or number <= 0:
            continue
        works.setdefault(number, credit)
        roles.setdefault(number, []).append(string_or_none(role) or "")
    ordered = sorted(works.items(), key=lambda item: _votes(item[1]), reverse=True)
    records = [
        found
        for number, work in ordered
        if (found := _work(kind, work, roles[number])) is not None
    ]
    return RelatedRecords(
        key=key,
        label=label,
        kind=kind,
        records=tuple(records[:_CREDITS_LENGTH]),
        total=len(records) if len(records) > _CREDITS_LENGTH else None,
    )


def _work(kind: str, credit: dict[str, object], roles: list[str]) -> Candidate | None:
    """A film or series in a person's credits: its year and what they did in it."""
    found = _candidate(kind, credit)
    if found is None:
        return None
    _title_key, _original_key, date_key = _TITLE_KEYS[kind]
    year = year_of(credit.get(date_key))
    role = ", ".join(dict.fromkeys(r for r in roles if r))
    line = " · ".join(part for part in (str(year) if year else "", role) if part)
    return replace(found, details=(line,) if line else ())
