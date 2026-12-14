"""TVmaze as an enrichment source: television series and the people in them.

Its API is free and needs no key. The data is licensed CC BY-SA 4.0, so the provider
declares a credit (`ProviderInfo.attribution`) and every record carries the address of
its page at TVmaze. Its terms let pictures be linked to and kept.

Each method sends one request, since a lookup is counted once against the rate. A
lookup by an IMDb or TheTVDB number is answered with a redirect to the record.
"""

import html
import re
from dataclasses import replace
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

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
from app.modules.enrichment.domain.source_health import SourceFailure
from app.modules.enrichment.domain.tvmaze_identifiers import parse_tvmaze_reference
from app.shared_kernel.errors import NotFoundError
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
_SITE: Final = "https://www.tvmaze.com"
_PICTURE_HOST: Final = "static.tvmaze.com"
_PICTURES: Final = f"https://{_PICTURE_HOST}/uploads/images"
# A picture is kept as its folder and file name, the size left out.
_PICTURE_ADDRESS: Final = re.compile(
    re.escape(_PICTURES)
    + r"/(?:medium_portrait|original_untouched)/([0-9]{1,8})/([0-9]{1,10}\.(?:jpg|png))"
)
_PICTURE_REF: Final = re.compile(r"[0-9]{1,8}~[0-9]{1,10}\.(?:jpg|png)")
_RECORD_ID: Final = re.compile(r"[1-9][0-9]{0,8}")
_IMDB: Final = re.compile(r"tt[0-9]{7,10}")
_LINKED_RECORD: Final = re.compile(r"/(?:shows|people)/([1-9][0-9]{0,8})$")
_TAGS: Final = re.compile(r"<[^>]*>")
_BREAKS: Final = re.compile(r"</p>|<br\s*/?>", re.IGNORECASE)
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
_INFO: Final = ProviderInfo(
    key="tvmaze",
    label="TVmaze",
    kinds=(
        RecordKind(key="tv", label="TV series"),
        RecordKind(key="person", label="People"),
    ),
    pictures_saveable=True,
    attribution="TV data from TVmaze.com, licensed CC BY-SA 4.0.",
    website=_SITE,
    search_hint="Or paste a TVmaze link, or tvmaze: and its number.",
    field_names=FIELD_NAMES,
)


class TvmazeProvider:
    """Searches TVmaze and fetches one record over the outbound client."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client."""
        self._http = http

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
        reference = parse_tvmaze_reference(query)
        if reference is not None:
            if offset or reference.kind not in (None, kind):
                return []
            return await self._by_number(kind, reference.id)
        part, key = ("shows", "show") if kind == "tv" else ("people", "person")
        response = await self._get(f"/search/{part}", {"q": query})
        matches = _read(json_array, response)
        size = min(max(limit, 1), _MAX_LIMIT)
        found = (
            _candidate(kind, _object(match).get(key))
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
        number = known.get(f"tvmaze{kind}", "")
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
        body = await self._record_body(kind, external_id)
        fields = _series_fields(body) if kind == "tv" else _person_fields(body)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            identifiers=_identifiers(kind, external_id, body),
            image=_picture_ref(body.get("image")),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record `external_id` and the records TVmaze links to it.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If TVmaze cannot be reached or read.
        """
        _require_kind(kind)
        body = await self._record_body(kind, external_id)
        found = _candidate(kind, body)
        if found is None:
            raise _unreadable("record has no number or name")
        groups = _series_links(body) if kind == "tv" else _person_links(body)
        return SourceRecord(
            record=replace(
                found, identifiers=_identifiers(kind, found.external_id, body)
            ),
            summary=_plain(body.get("summary")),
            related=tuple(group for group in groups if group.records),
        )

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture `ref` at the size shown in a list.

        Raises:
            NotFoundError: If `ref` is not a picture name, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self._picture(ref, "medium_portrait", MAX_PICTURE_BYTES)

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
                f"{_PICTURES}/{size}/{ref.replace('~', '/')}",
                host=_PICTURE_HOST,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise _unavailable(exc) from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("TVmaze has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def _by_number(self, kind: str, number: str) -> list[Candidate]:
        """The record with this number as a list of one, or none when there is none."""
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
            raise _unavailable(exc) from exc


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


def _object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _embedded(body: Mapping[str, object], name: str) -> list[dict[str, object]]:
    return [_object(entry) for entry in _list(_object(body.get("_embedded")).get(name))]


def _named(value: object) -> str | None:
    return string_or_none(_object(value).get("name"))


def _plain(value: object) -> str | None:
    """A summary as text: TVmaze writes it as a little HTML."""
    marked = string_or_none(value)
    if marked is None:
        return None
    text = html.unescape(_TAGS.sub("", _BREAKS.sub("\n", marked)))
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line) or None


def _picture_ref(image: object) -> str | None:
    address = string_or_none(_object(image).get("medium"))
    found = _PICTURE_ADDRESS.fullmatch(address) if address else None
    return f"{found.group(1)}~{found.group(2)}" if found else None


def _page_url(kind: str, number: object) -> str:
    return f"{_SITE}/{'shows' if kind == 'tv' else 'people'}/{number}"


def _network(body: Mapping[str, object]) -> dict[str, object]:
    """Where a series is shown: its television network, or its streaming service."""
    return _object(body.get("network")) or _object(body.get("webChannel"))


def _country(value: object) -> str | None:
    return _named(_object(value).get("country"))


def _candidate(kind: str, doc: object) -> Candidate | None:
    """A search result, or a record read by its number, as a candidate."""
    body = _object(doc)
    number = whole_number(body.get("id"))
    title = string_or_none(body.get("name"))
    if number is None or number <= 0 or title is None:
        return None
    lines: tuple[str | None, ...]
    if kind == "tv":
        year = year_of(body.get("premiered"))
        facts = [str(year) if year else None, _named(_network(body))]
        lines = (
            " · ".join(f for f in facts if f) or None,
            shorten(_plain(body.get("summary"))),
        )
    else:
        born = year_of(body.get("birthday"))
        facts = [f"born {born}" if born else None, _country(body)]
        lines = (" · ".join(f for f in facts if f) or None,)
    return Candidate(
        external_id=str(number),
        title=title,
        details=tuple(line for line in lines if line),
        image=_picture_ref(body.get("image")),
        url=_page_url(kind, number),
        identifiers=identifiers([(f"tvmaze{kind}", str(number))]),
    )


def _identifiers(kind: str, number: str, body: Mapping[str, object]) -> tuple[str, ...]:
    externals = _object(body.get("externals"))
    tvdb = whole_number(externals.get("thetvdb"))
    return identifiers(
        [
            (f"tvmaze{kind}", number),
            ("imdb", string_or_none(externals.get("imdb"))),
            ("tvdbtv", str(tvdb) if tvdb else None),
        ]
    )


def _series_fields(body: dict[str, object]) -> dict[str, object]:
    network = _network(body)
    seasons = _embedded(body, "seasons")
    cast = (_named(entry.get("person")) for entry in _embedded(body, "cast"))
    runtime = whole_number(body.get("averageRuntime")) or whole_number(
        body.get("runtime")
    )
    return {
        "url": _page_url("tv", whole_number(body.get("id"))),
        "name": string_or_none(body.get("name")) or "",
        "overview": _plain(body.get("summary")),
        "first_air_date": string_or_none(body.get("premiered")),
        "first_air_year": year_of(body.get("premiered")),
        "last_air_date": string_or_none(body.get("ended")),
        "number_of_seasons": len(seasons) or None,
        "episode_run_time": runtime,
        "genres": [g for g in _list(body.get("genres")) if isinstance(g, str) and g],
        "creators": [
            name
            for entry in _embedded(body, "crew")
            if entry.get("type") == "Creator" and (name := _named(entry.get("person")))
        ],
        "cast": list(dict.fromkeys(name for name in cast if name))[:_CAST_LENGTH],
        "networks": [name] if (name := _named(network)) else [],
        "origin_country": [c] if (c := _country(network)) else [],
        "original_language": string_or_none(body.get("language")),
        "status": string_or_none(body.get("status")),
        "imdb_id": string_or_none(_object(body.get("externals")).get("imdb")),
        "homepage": string_or_none(body.get("officialSite")),
    }


def _person_fields(body: dict[str, object]) -> dict[str, object]:
    shows = (
        _named(_object(entry.get("_links")).get("show"))
        for entry in _embedded(body, "castcredits")
        if not entry.get("self")
    )
    return {
        "url": _page_url("person", whole_number(body.get("id"))),
        "name": string_or_none(body.get("name")) or "",
        "birthday": string_or_none(body.get("birthday")),
        "deathday": string_or_none(body.get("deathday")),
        "gender": string_or_none(body.get("gender")),
        "country": _country(body),
        "known_for": list(dict.fromkeys(s for s in shows if s))[:_KNOWN_FOR_LENGTH],
    }


def _linked(kind: str, link: object, detail: str | None = None) -> Candidate | None:
    """A record named in a link or an entry, with what it was to the other one."""
    entry = _object(link)
    address = string_or_none(entry.get("href"))
    found = _LINKED_RECORD.search(address) if address else None
    number = found.group(1) if found else None
    candidate = _candidate(kind, {**entry, "id": int(number)} if number else entry)
    if candidate is None or detail is None:
        return candidate
    return replace(candidate, details=(detail, *candidate.details), link_detail=detail)


def _group(
    key: str, label: str, kind: str, records: list[Candidate | None]
) -> RelatedRecords:
    once: dict[str, Candidate] = {}
    for record in records:
        if record is not None:
            once.setdefault(record.external_id, record)
    return RelatedRecords(
        key=key,
        label=label,
        kind=kind,
        records=tuple(once.values())[:_GROUP_LENGTH],
    )


def _series_links(body: dict[str, object]) -> list[RelatedRecords]:
    creators = [
        _linked("person", entry.get("person"))
        for entry in _embedded(body, "crew")
        if entry.get("type") == "Creator"
    ]
    cast = [
        _linked("person", entry.get("person"), _named(entry.get("character")))
        for entry in _embedded(body, "cast")
    ]
    return [
        _group("creators", "Created by", "person", creators),
        _group("cast", "Cast", "person", cast),
    ]


def _person_links(body: dict[str, object]) -> list[RelatedRecords]:
    roles = []
    for entry in _embedded(body, "castcredits"):
        links = _object(entry.get("_links"))
        roles.append(_linked("tv", links.get("show"), _named(links.get("character"))))
    return [_group("roles", "Acted in", "tv", roles)]
