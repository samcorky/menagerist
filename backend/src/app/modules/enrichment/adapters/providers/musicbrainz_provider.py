"""MusicBrainz as an enrichment source: releases, release groups and artists.

A release is one issue of an album (a CD, a vinyl pressing), a release group the album
itself, an artist a person or a band. Each lookup is one request, because MusicBrainz
allows an application one request a second: a record is read with everything it needs
in the same reply. MusicBrainz's own field names are returned, and a person's item type
decides which they fill. Cover art comes from the Cover Art Archive, which redirects to
the Internet Archive; its images carry their owners' rights, so they are shown, not kept
(`pictures_saveable`).
"""

import asyncio
import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    MAX_PICTURE_BYTES,
    picture_type,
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
    json_object,
)
from app.shared_kernel.value_conversion import clock_time

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://musicbrainz.org/ws/2"
SITE_URL: Final = "https://musicbrainz.org"
_HOST: Final = "musicbrainz.org"
# A release with its tracks can run long; a box set of hundreds must still fit.
MAX_BODY_BYTES: Final = 3_145_728
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# MusicBrainz answers 503 with a Retry-After of a second or so when it is busy. A short
# one is waited out once; a longer one is the source asking for quiet, and is not.
_RETRY_UP_TO: Final = 2
_MAX_WORDS: Final = 8
_MAX_TRACKS: Final = 500
_MAX_GENRES: Final = 10
_MAX_ALIASES: Final = 10
_ID: Final = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID: Final = re.compile(_ID)
_BARCODE: Final = re.compile(r"[0-9]{8,14}")
# Characters Lucene reads as syntax, which a person's words must not be taken for.
_LUCENE_SPECIAL: Final = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
# A picture is named by the kind of record it is of and that record's id: the only
# things put in an address, so a reference is one of these or it is not asked for.
_COVER_REF: Final = re.compile(rf"(release|group):({_ID})")
_COVER_URL: Final = "https://coverartarchive.org/{kind}/{id}/front-{size}"
_COVER_KINDS: Final = {"release": "release", "group": "release-group"}
_SMALL: Final = 250
_LARGE: Final = 1200
_UNREACHABLE: Final = "MusicBrainz could not be reached just now. Try again later."
_UNREADABLE: Final = "MusicBrainz sent a reply Menagerist could not read."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INCLUDES: Final = {
    "release": "artist-credits+labels+recordings+release-groups+genres+url-rels",
    "release_group": "artist-credits+genres+url-rels+releases",
    "artist": "genres+url-rels+aliases+artist-rels+release-groups",
}
# Most records a page lists in one group; a long discography is cut, newest first.
_MAX_RELATED: Final = 25
# What each kind is called in an address and in a search reply.
_PATHS: Final = {
    "release": ("release", "releases"),
    "release_group": ("release-group", "release-groups"),
    "artist": ("artist", "artists"),
}
# What a lookup by web address returns for each kind (see `find`), and what to ask for.
_ADDRESS_KINDS: Final = {"artist": "artist", "release_group": "release_group"}
_ADDRESS_INCLUDE: Final = {
    "artist": "artist-rels",
    "release_group": "release-group-rels",
}
_IDENTIFIER_SCHEMES: Final = {
    "release": "mbrelease",
    "release_group": "mbgroup",
    "artist": "mbartist",
}
_INFO: Final = ProviderInfo(
    key="musicbrainz",
    label="MusicBrainz",
    kinds=(
        RecordKind(key="release", label="Releases"),
        RecordKind(key="release_group", label="Albums"),
        RecordKind(key="artist", label="Artists"),
    ),
    needs_api_key=False,
    # Cover art belongs to its owners: shown live, not kept.
    pictures_saveable=False,
    attribution=(
        "Music data comes from MusicBrainz, an open music encyclopedia (CC0). Cover "
        + "art comes from the Cover Art Archive and can carry its owners' rights."
    ),
    website="https://musicbrainz.org",
    search_hint="Or search by barcode, or paste a MusicBrainz id.",
    field_names=FIELD_NAMES,
)


def _object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _text(value: object) -> str | None:
    return string_or_none(value)


class MusicBrainzProvider:
    """Searches MusicBrainz and reads one record over the outbound client."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http.for_service(OutboundService.MUSICBRAINZ)

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """Whether a key is set; this source needs none."""
        return False

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` matching `text`, from `offset` on.

        A release is found by barcode, or by words of its title and artist; a release
        group and an artist by words of their names. A pasted MusicBrainz id finds the
        one record it names.
        """
        _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        offset = max(offset, 0)
        if _UUID.fullmatch(query.lower()):
            # That record is the whole answer, so a later window has nothing.
            return [] if offset else await self._by_id(kind, query.lower())
        path, plural = _PATHS[kind]
        response = await self._request(
            f"/{path}",
            {
                "query": _search_query(kind, query),
                "fmt": "json",
                "limit": min(max(limit, 1), _MAX_LIMIT),
                "offset": offset,
            },
        )
        docs = _list(_body(response).get(plural))
        found = (_candidate(kind, doc) for doc in docs)
        return [candidate for candidate in found if candidate is not None]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return a record by its own MusicBrainz id, or a release by its barcode.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        known = dict(identifier.partition(":")[::2] for identifier in identifiers)
        own = known.get(_IDENTIFIER_SCHEMES[kind], "")
        if _UUID.fullmatch(own):
            return await self._by_id(kind, own)
        barcode = known.get("barcode", "").lstrip("0")
        if kind == "release" and barcode and _BARCODE.fullmatch(barcode.zfill(8)):
            return await self.search(kind, barcode.zfill(8), limit=1)
        # MusicBrainz states the Wikidata and IMDb pages of what it holds, so another
        # source's id for the same artist or album meets it there.
        for address in _addresses(kind, known):
            found = await self._by_address(kind, address)
            if found:
                return found
        return []

    async def _by_address(self, kind: str, address: str) -> list[Candidate]:
        """The records of `kind` that MusicBrainz links to this web address."""
        if kind not in _ADDRESS_KINDS:
            return []
        response = await self._request(
            "/url",
            {"resource": address, "inc": _ADDRESS_INCLUDE[kind], "fmt": "json"},
            missing_ok=True,
        )
        if response.status == HTTPStatus.NOT_FOUND:
            return []
        found = (
            _candidate(kind, _object(_object(relation).get(_ADDRESS_KINDS[kind])))
            for relation in _list(_body(response).get("relations"))
        )
        return list({c.external_id: c for c in found if c is not None}.values())

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with MusicBrainz's own field names.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If the request fails.
        """
        _require_kind(kind)
        body = await self._lookup(kind, external_id)
        fields = _FIELDS[kind](body)
        return EnrichedRecord(
            external_id=_id_of(body),
            kind=kind,
            fields=fields,
            identifiers=_record_identifiers(kind, body, fields),
            image=_cover_ref(kind, body),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return a record with the artists it is credited to.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If the request fails.
        """
        _require_kind(kind)
        body = await self._lookup(kind, external_id)
        fields = _FIELDS[kind](body)
        found = _candidate(kind, body)
        if found is None:
            raise _unreadable("record has no title")
        record = Candidate(
            external_id=found.external_id,
            title=found.title,
            details=found.details,
            image=_cover_ref(kind, body) or found.image,
            url=found.url,
            identifiers=_record_identifiers(kind, body, fields),
        )
        return SourceRecord(
            record=record, summary=_summary(kind, fields), related=_related(kind, body)
        )

    async def _by_id(self, kind: str, external_id: str) -> list[Candidate]:
        """The one record with this id, or none when there is no such record."""
        try:
            body = await self._lookup(kind, external_id)
        except NotFoundError:
            return []
        found = _candidate(kind, body)
        return [found] if found else []

    async def _lookup(self, kind: str, external_id: str) -> dict[str, object]:
        """Read one record with everything its fields use, in a single request."""
        path, _plural = _PATHS[kind]
        words = kind.replace("_", " ")
        wanted = external_id.strip().lower()
        if not _UUID.fullmatch(wanted):
            msg = f"MusicBrainz has no {words} '{external_id}'."
            raise NotFoundError(msg)
        response = await self._request(
            f"/{path}/{wanted}",
            {"inc": _INCLUDES[kind], "fmt": "json"},
            missing_ok=True,
        )
        if response.status == HTTPStatus.NOT_FOUND:
            msg = f"MusicBrainz has no {words} '{external_id}'."
            raise NotFoundError(msg)
        body = _body(response)
        if not _UUID.fullmatch(_id_of(body)):
            raise _unreadable("record has no id")
        return body

    async def _request(
        self,
        path: str,
        params: Mapping[str, str | int],
        *,
        missing_ok: bool = False,
    ) -> OutboundResponse:
        """Get `path`, refusing a reply that is another host's or not a success.

        A busy answer with a short Retry-After is waited out and asked again once.
        """
        for attempt in range(2):
            try:
                return await checked_get(
                    self._http,
                    f"{BASE_URL}{path}",
                    host=_HOST,
                    params=params,
                    max_bytes=MAX_BODY_BYTES,
                    also_return=(HTTPStatus.NOT_FOUND,) if missing_ok else (),
                )
            except OutboundReplyError as exc:
                wait = exc.retry_after
                if (
                    attempt == 0
                    and exc.problem in _TRY_AGAIN
                    and wait is not None
                    and wait <= _RETRY_UP_TO
                ):
                    await asyncio.sleep(wait)
                    continue
                raise noted(_unavailable(exc), f"get {path}") from exc
        raise AssertionError("unreachable")  # pragma: no cover

    async def image(self, ref: str) -> ProviderImage:
        """Return the small cover for the reference `ref`.

        Raises:
            NotFoundError: If `ref` is not a cover reference, or there is no cover.
            ProviderUnavailableError: If the cover cannot be fetched, or is not a
                picture.
        """
        return await self._cover(ref, _SMALL, MAX_PICTURE_BYTES)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the large cover for the reference `ref`.

        Raises:
            NotFoundError: If `ref` is not a cover reference, or there is no cover.
            ProviderUnavailableError: If the cover cannot be fetched, or is not a
                picture.
        """
        return await self._cover(ref, _LARGE, MAX_LARGE_PICTURE_BYTES)

    async def _cover(self, ref: str, size: int, max_bytes: int) -> ProviderImage:
        """Fetch the cover `ref` names from the Cover Art Archive."""
        found = _COVER_REF.fullmatch(ref)
        if found is None:
            raise NotFoundError("MusicBrainz has no such cover.")
        url = _COVER_URL.format(
            kind=_COVER_KINDS[found.group(1)], id=found.group(2), size=size
        )
        try:
            response = await checked_get(
                self._http,
                url,
                # Covers are served from the Internet Archive after a redirect.
                host=None,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"cover {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("MusicBrainz has no such cover.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("cover is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "musicbrainz request failed",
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
    logger.warning("musicbrainz reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"MusicBrainz does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _body(response: OutboundResponse) -> dict[str, object]:
    """Parse a reply as a JSON object, or say it could not be read."""
    try:
        return json_object(response)
    except OutboundReplyError as exc:
        raise _unreadable("not a json object") from exc


def _words(text: str) -> list[str]:
    """The words of a search, each with Lucene's syntax characters made plain."""
    return [_LUCENE_SPECIAL.sub(r"\\\1", word) for word in text.split()[:_MAX_WORDS]]


def _search_query(kind: str, text: str) -> str:
    """The Lucene query for `text`: a barcode, or each word in a name or artist."""
    digits = re.sub(r"[ -]", "", text)
    if kind == "release" and _BARCODE.fullmatch(digits):
        bare = digits.lstrip("0")
        variants = dict.fromkeys(
            (digits, bare, bare.zfill(12), bare.zfill(13), bare.zfill(14))
        )
        return " OR ".join(f"barcode:{variant}" for variant in variants)
    fields = {
        "release": ("release", "artist"),
        "release_group": ("releasegroup", "artist"),
        "artist": ("artist", "alias"),
    }[kind]
    return " AND ".join(
        "(" + " OR ".join(f"{field}:{word}" for field in fields) + ")"
        for word in _words(text)
    )


def _addresses(kind: str, known: Mapping[str, str]) -> list[str]:
    """The web addresses MusicBrainz would hold for the ids another source shares."""
    found: list[str] = []
    wikidata = known.get("wikidata", "")
    if wikidata:
        found.append(f"https://www.wikidata.org/wiki/{wikidata}")
    imdb = known.get("imdb", "")
    if kind == "artist" and (viaf := known.get("viaf")):
        found.append(f"https://viaf.org/viaf/{viaf}")
    discogs = known.get(f"discogs{_DISCOGS_PAGES[kind][0]}")
    if discogs:
        found.append(f"https://www.discogs.com/{_DISCOGS_PAGES[kind][0]}/{discogs}")
    # An IMDb name page is a person's or a band's; an album has none.
    if kind == "artist" and imdb.startswith("nm"):
        found.append(f"https://www.imdb.com/name/{imdb}/")
    return found


def _id_of(body: Mapping[str, object]) -> str:
    return str(body.get("id", ""))


def _credit_name(entry: Mapping[str, object]) -> str | None:
    """An artist credit's name as credited, else the artist's own name."""
    return _text(entry.get("name")) or _text(_object(entry.get("artist")).get("name"))


def _credit_names(body: Mapping[str, object]) -> list[str]:
    """The artists a record is credited to, as they are credited."""
    names = (
        _credit_name(_object(credit)) for credit in _list(body.get("artist-credit"))
    )
    return [name for name in names if name]


def _credit_line(body: Mapping[str, object]) -> str:
    """The credit as it reads, with the joining words ("A feat. B")."""
    parts = []
    for credit in _list(body.get("artist-credit")):
        entry = _object(credit)
        name = _credit_name(entry)
        if name:
            parts.append(name + (_text(entry.get("joinphrase")) or ""))
    return "".join(parts).strip()


def _credited(body: Mapping[str, object]) -> tuple[Candidate, ...]:
    """The artists a record is credited to, each as a candidate."""
    found = (
        _candidate("artist", _object(_object(credit).get("artist")))
        for credit in _list(body.get("artist-credit"))
    )
    return tuple(candidate for candidate in found if candidate is not None)


def _group(
    key: str, label: str, kind: str, found: Sequence[Candidate | None]
) -> tuple[RelatedRecords, ...]:
    """One group of related records, each once and none missing; no group when empty."""
    unique = {item.external_id: item for item in found if item is not None}
    records = tuple(unique.values())[:_MAX_RELATED]
    if not records:
        return ()
    return (RelatedRecords(key=key, label=label, kind=kind, records=records),)


def _newest_first(
    entries: Sequence[object], date_key: str
) -> list[Mapping[str, object]]:
    """The entries with the latest date first; one with no date goes last."""
    objects = [_object(entry) for entry in entries]
    return sorted(
        objects, key=lambda entry: _text(entry.get(date_key)) or "", reverse=True
    )


def _band_links(body: Mapping[str, object], direction: str) -> list[Candidate | None]:
    """The artists a "member of band" relation names, in the direction asked for."""
    return [
        _candidate("artist", _object(_object(relation).get("artist")))
        for relation in _list(body.get("relations"))
        if _object(relation).get("type") == "member of band"
        and _object(relation).get("direction") == direction
    ]


def _related(kind: str, body: Mapping[str, object]) -> tuple[RelatedRecords, ...]:
    """The records MusicBrainz states are linked to this one, as groups."""
    if kind == "artist":
        albums = _newest_first(_list(body.get("release-groups")), "first-release-date")
        return (
            # At a band, its members are the far end "backward"; at a person, the
            # bands they belong to are "forward".
            *_group("members", "Members", "artist", _band_links(body, "backward")),
            *_group("member-of", "Member of", "artist", _band_links(body, "forward")),
            *_group(
                "albums",
                "Albums",
                "release_group",
                [_candidate("release_group", album) for album in albums],
            ),
        )
    if kind == "release_group":
        releases = _newest_first(_list(body.get("releases")), "date")
        return (
            *_group("artists", "By", "artist", list(_credited(body))),
            *_group(
                "releases",
                "Releases",
                "release",
                [_candidate("release", release) for release in releases],
            ),
        )
    return (
        *_group("artists", "By", "artist", list(_credited(body))),
        *_group(
            "album",
            "Album",
            "release_group",
            [_candidate("release_group", body.get("release-group"))],
        ),
    )


def _year(date: str | None) -> int | None:
    """The year a MusicBrainz date (`1969`, `1969-09`, `1969-09-26`) begins with."""
    found = re.match(r"([0-9]{4})", date or "")
    return int(found.group(1)) if found else None


def _duration(milliseconds: object) -> str | None:
    """A length in milliseconds as `m:ss`, or `h:mm:ss` for an hour or more."""
    total = whole_number(milliseconds)
    if total is None or total <= 0:
        return None
    return clock_time(round(total / 1000))


def _genres(body: Mapping[str, object]) -> list[str]:
    """The most agreed-on genres first."""
    entries = [_object(entry) for entry in _list(body.get("genres"))]
    entries.sort(key=lambda e: -(whole_number(e.get("count")) or 0))
    names = (_text(entry.get("name")) for entry in entries)
    return [name for name in names if name][:_MAX_GENRES]


def _labels(body: Mapping[str, object]) -> tuple[list[str], list[str]]:
    """The labels and catalogue numbers of a release, each once, in order."""
    labels: list[str] = []
    numbers: list[str] = []
    for info in _list(body.get("label-info")):
        entry = _object(info)
        label = _text(_object(entry.get("label")).get("name"))
        number = _text(entry.get("catalog-number"))
        if label and label not in labels:
            labels.append(label)
        if number and number not in numbers:
            numbers.append(number)
    return labels, numbers


def _media(body: Mapping[str, object]) -> list[dict[str, object]]:
    return [_object(entry) for entry in _list(body.get("media"))]


def _tracks(
    media: Sequence[Mapping[str, object]],
) -> tuple[list[dict[str, object]], int]:
    """The track list as rows of position, title and seconds, and the whole length.

    Discs are numbered ahead of the track when there are several ("2-3.").
    """
    rows: list[dict[str, object]] = []
    total_ms = 0
    for disc, entry in enumerate(media, start=1):
        for track in _list(entry.get("tracks")):
            item = _object(track)
            title = _text(item.get("title"))
            if not title:
                continue
            length = whole_number(item.get("length"))
            if length and length > 0:
                total_ms += length
            number = _text(item.get("number")) or str(len(rows) + 1)
            where = f"{disc}-{number}" if len(media) > 1 else number
            row: dict[str, object] = {"position": where, "title": title}
            if length and length > 0:
                row["duration"] = round(length / 1000)
            if len(rows) < _MAX_TRACKS:
                rows.append(row)
    return rows, total_ms // 1000


def _formats(media: Sequence[Mapping[str, object]]) -> list[str]:
    seen: list[str] = []
    for entry in media:
        name = _text(entry.get("format"))
        if name and name not in seen:
            seen.append(name)
    return seen


def _link(body: Mapping[str, object], kind: str) -> str | None:
    """The address a record links to for the relationship `kind`."""
    for relation in _list(body.get("relations")):
        entry = _object(relation)
        if entry.get("type") == kind:
            resource = _text(_object(entry.get("url")).get("resource"))
            if resource:
                return resource
    return None


def _remote_id(body: Mapping[str, object], kind: str, pattern: str) -> str | None:
    """The id in another database a record links to, such as its IMDb or Wikidata id."""
    found = re.search(pattern, _link(body, kind) or "")
    return found.group(1) if found else None


def _release_fields(body: Mapping[str, object]) -> dict[str, object]:
    """MusicBrainz's own field names for a release; missing data is empty or None."""
    media = _media(body)
    tracks, seconds = _tracks(media)
    labels, numbers = _labels(body)
    group = _object(body.get("release-group"))
    date = _text(body.get("date"))
    count = sum(whole_number(entry.get("track-count")) or 0 for entry in media)
    language = _text(_object(body.get("text-representation")).get("language"))
    return {
        "title": _text(body.get("title")) or "",
        "disambiguation": _text(body.get("disambiguation")),
        "artists": _credit_names(body),
        "artist": _credit_line(body) or None,
        "release_date": date,
        "release_year": _year(date),
        "country": _text(body.get("country")),
        "labels": labels,
        "catalogue_numbers": numbers,
        "barcode": _text(body.get("barcode")),
        "formats": _formats(media),
        "disc_count": len(media) or None,
        "track_count": count or None,
        "length": _duration(seconds * 1000) if seconds else None,
        "tracks": tracks,
        "genres": _genres(body) or _genres(group),
        "status": _text(body.get("status")),
        "packaging": _text(body.get("packaging")),
        "release_type": _text(group.get("primary-type")),
        "language": language,
        "asin": _text(body.get("asin")),
        "url": f"{SITE_URL}/release/{_id_of(body)}",
    }


def _group_fields(body: Mapping[str, object]) -> dict[str, object]:
    """MusicBrainz's own field names for a release group (the album itself)."""
    date = _text(body.get("first-release-date"))
    types = (_text(entry) for entry in _list(body.get("secondary-types")))
    return {
        "title": _text(body.get("title")) or "",
        "disambiguation": _text(body.get("disambiguation")),
        "artists": _credit_names(body),
        "artist": _credit_line(body) or None,
        "first_release_date": date,
        "first_release_year": _year(date),
        "release_type": _text(body.get("primary-type")),
        "secondary_types": [name for name in types if name],
        "genres": _genres(body),
        "wikidata_id": _remote_id(body, "wikidata", r"(Q[0-9]+)"),
        "url": f"{SITE_URL}/release-group/{_id_of(body)}",
    }


def _artist_fields(body: Mapping[str, object]) -> dict[str, object]:
    """MusicBrainz's own field names for an artist: a person, or a band."""
    span = _object(body.get("life-span"))
    begin = _text(span.get("begin"))
    end = _text(span.get("end"))
    person = body.get("type") == "Person"
    names = (_text(_object(entry).get("name")) for entry in _list(body.get("aliases")))
    aliases = [name for name in names if name and name != body.get("name")]
    born_at = _text(_object(body.get("begin-area")).get("name"))
    return {
        "name": _text(body.get("name")) or "",
        "sort_name": _text(body.get("sort-name")),
        "disambiguation": _text(body.get("disambiguation")),
        "type": _text(body.get("type")),
        "gender": _text(body.get("gender")),
        "country": _text(body.get("country")),
        "area": _text(_object(body.get("area")).get("name")),
        # A person is born and dies; a band forms and disbands.
        "birth_date": begin if person else None,
        "birth_year": _year(begin) if person else None,
        "birth_place": {"label": born_at} if person and born_at else None,
        "death_date": end if person else None,
        "death_year": _year(end) if person else None,
        "formed": None if person else begin,
        "formed_year": None if person else _year(begin),
        "disbanded": None if person else end,
        "disbanded_year": None if person else _year(end),
        "aliases": list(dict.fromkeys(aliases))[:_MAX_ALIASES],
        "genres": _genres(body),
        "website": _link(body, "official homepage"),
        "imdb_id": _remote_id(body, "IMDb", r"((?:nm|tt)[0-9]{7,10})"),
        "wikidata_id": _remote_id(body, "wikidata", r"(Q[0-9]+)"),
        "url": f"{SITE_URL}/artist/{_id_of(body)}",
    }


# The Discogs page each kind has: the scheme's name and the address its number is in.
_DISCOGS_PAGES: Final = {
    "artist": ("artist", r"discogs\.com/artist/([0-9]+)"),
    "release_group": ("master", r"discogs\.com/master/([0-9]+)"),
    "release": ("release", r"discogs\.com/release/([0-9]+)"),
}


_FIELDS: Final = {
    "release": _release_fields,
    "release_group": _group_fields,
    "artist": _artist_fields,
}


def _record_identifiers(
    kind: str, body: Mapping[str, object], fields: Mapping[str, object]
) -> tuple[str, ...]:
    """The record's own id, and the ids other databases know it by."""
    pairs: list[tuple[str, object]] = [(_IDENTIFIER_SCHEMES[kind], _id_of(body))]
    if kind == "release":
        pairs.append(("barcode", fields.get("barcode")))
        pairs.append(("mbgroup", _object(body.get("release-group")).get("id")))
    pairs.append(("wikidata", fields.get("wikidata_id")))
    pairs.append(("imdb", fields.get("imdb_id")))
    # The other databases it states a page for, so their records meet this one by id.
    discogs = _DISCOGS_PAGES[kind]
    pairs.append((f"discogs{discogs[0]}", _remote_id(body, "discogs", discogs[1])))
    if kind == "artist":
        pairs.append(("viaf", _remote_id(body, "VIAF", r"viaf\.org/viaf/([0-9]+)")))
        pairs.extend(("isni", isni) for isni in _list(body.get("isnis")))
    return identifiers(pairs)


def _cover_ref(kind: str, body: Mapping[str, object]) -> str | None:
    """The reference to a record's cover.

    A release says whether the Cover Art Archive has a front for it. An album does not,
    but the archive answers for it with the front of any of its releases, so it is
    offered, and no cover found leaves the empty box a record with no picture has.
    """
    if kind == "release_group":
        return f"group:{_id_of(body)}"
    archive = _object(body.get("cover-art-archive"))
    if kind == "release" and archive.get("front") is True:
        return f"release:{_id_of(body)}"
    return None


def _titled(title: str, note: str | None) -> str:
    """The title with the note that tells editions apart, bracketed unless it is."""
    if not note:
        return title
    return f"{title} {note}" if note.startswith("(") else f"{title} ({note})"


def _artist_candidate(body: Mapping[str, object], identifier: str) -> Candidate | None:
    """An artist, from a search result or a record, as a candidate."""
    name = _text(body.get("name"))
    if name is None:
        return None
    span = _object(body.get("life-span"))
    begin = _year(_text(span.get("begin")))
    end = _year(_text(span.get("end")))
    if begin and end:
        years: str | None = f"{begin} to {end}"
    else:
        years = f"from {begin}" if begin else None
    about = " · ".join(
        part
        for part in (_text(body.get("type")), _text(body.get("country")), years)
        if part
    )
    return Candidate(
        external_id=identifier,
        title=name,
        details=tuple(
            line for line in (about, _text(body.get("disambiguation"))) if line
        ),
        url=f"{SITE_URL}/artist/{identifier}",
        identifiers=identifiers([("mbartist", identifier)]),
    )


def _group_candidate(body: Mapping[str, object], identifier: str) -> Candidate | None:
    """A release group, from a search result or a record, as a candidate."""
    title = _text(body.get("title"))
    if title is None:
        return None
    note = _text(body.get("disambiguation"))
    year = _year(_text(body.get("first-release-date")))
    who = " · ".join(part for part in (_credit_line(body), str(year or "")) if part)
    types = [_text(body.get("primary-type"))] + [
        _text(entry) for entry in _list(body.get("secondary-types"))
    ]
    return Candidate(
        external_id=identifier,
        title=_titled(title, note),
        details=tuple(
            line for line in (who, " · ".join(t for t in types if t)) if line
        ),
        image=f"group:{identifier}",
        url=f"{SITE_URL}/release-group/{identifier}",
        identifiers=identifiers([("mbgroup", identifier)]),
    )


def _release_candidate(body: Mapping[str, object], identifier: str) -> Candidate | None:
    """A release, from a search result or a record, as a candidate."""
    title = _text(body.get("title"))
    if title is None:
        return None
    note = _text(body.get("disambiguation"))
    year = _year(_text(body.get("date")))
    who = " · ".join(part for part in (_credit_line(body), str(year or "")) if part)
    labels, numbers = _labels(body)
    label_line = " · ".join(
        part for part in (", ".join(labels), ", ".join(numbers)) if part
    )
    media = _media(body)
    count = whole_number(body.get("track-count")) or sum(
        whole_number(entry.get("track-count")) or 0 for entry in media
    )
    format_line = " · ".join(
        part
        for part in (
            ", ".join(_formats(media)),
            f"{count} tracks" if count else "",
            _text(body.get("country")) or "",
        )
        if part
    )
    barcode = _text(body.get("barcode"))
    lines = (who, label_line, format_line, f"Barcode {barcode}" if barcode else "")
    return Candidate(
        external_id=identifier,
        title=_titled(title, note),
        details=tuple(line for line in lines if line),
        image=f"release:{identifier}",
        url=f"{SITE_URL}/release/{identifier}",
        identifiers=identifiers([("mbrelease", identifier), ("barcode", barcode)]),
    )


def _candidate(kind: str, doc: object) -> Candidate | None:
    """A search result, or a record, as a candidate; None without an id and a name."""
    body = _object(doc)
    identifier = _text(body.get("id"))
    if identifier is None or not _UUID.fullmatch(identifier):
        return None
    if kind == "artist":
        return _artist_candidate(body, identifier)
    if kind == "release_group":
        return _group_candidate(body, identifier)
    return _release_candidate(body, identifier)


def _summary(kind: str, fields: Mapping[str, object]) -> str | None:
    """A line about the record, as MusicBrainz has no description of its own."""
    keys = ("type", "area") if kind == "artist" else ("release_type", "status")
    parts = [str(fields[key]) for key in keys if isinstance(fields.get(key), str)]
    genres = fields.get("genres")
    if isinstance(genres, list) and genres:
        parts.append(", ".join(str(genre) for genre in genres[:5]))
    return " · ".join(parts) or None
