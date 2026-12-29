"""Discogs as an enrichment source: releases, master releases, artists and labels.

A release is one pressing of a record or CD, a master release the album its pressings
share. Uses Discogs' version 2 API with the owner's own personal access token, sent in
a header and never logged. Each lookup is one request. Release data is CC0 and may be
kept on an item; pictures are restricted data, so they are shown live and never kept
(`pictures_saveable`). A record's picture is named by the path of the signed address
Discogs gave for it, with `~` for `/`.

A search also finds a record by its number (see `discogs_identifiers`), and a release
by its barcode.
"""

import re
from dataclasses import replace
from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    picture_type,
    string_or_none,
    strings,
    whole_number,
)
from app.modules.enrichment.domain.discogs_identifiers import parse_discogs_reference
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
from app.shared_kernel.value_conversion import clock_seconds

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://api.discogs.com"
SITE_URL: Final = "https://www.discogs.com"
_HOST: Final = "api.discogs.com"
_PICTURE_HOST: Final = "i.discogs.com"
_PICTURE_PREFIX: Final = f"https://{_PICTURE_HOST}/"
# A signed picture path: no dot but the one before the extension, so never `..`.
_PICTURE_REF: Final = re.compile(
    r"[A-Za-z0-9_-]+(?:~[A-Za-z0-9_:-]+)*\.(?:jpe?g|png|gif)"
)
MAX_PICTURE_REF: Final = 512
# What Discogs' terms allow anything it sends to be kept for.
_PICTURE_AGE: Final = timedelta(hours=6)
_RECORD_ID: Final = re.compile(r"[1-9][0-9]{0,11}")
_BARCODE: Final = re.compile(r"[0-9]{8,14}")
# A release of a long box set, or a much-released artist, runs long.
MAX_BODY_BYTES: Final = 4_194_304
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# The most results Discogs gives on one page.
_MAX_PAGE_SIZE: Final = 100
_MAX_TRACKS: Final = 500
_MAX_NAMES: Final = 10
_MAX_RELATED: Final = 25
_SUMMARY_LENGTH: Final = 2000
_UNREACHABLE: Final = "Discogs could not be reached just now. Try again later."
_UNREADABLE: Final = "Discogs sent a reply Menagerist could not read."
_NO_TOKEN: Final = (
    "Discogs has no access token on this server. An administrator needs to set one."
)
_BAD_TOKEN: Final = "Discogs did not accept the access token set on this server."
# The seconds Discogs counts requests over.
_RATE_WINDOW: Final = 60
_REMAINING: Final = "x-discogs-ratelimit-remaining"
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
# Discogs writes `Name (2)` to tell apart two of a name.
_NUMBERED_NAME: Final = re.compile(r" \([0-9]+\)$")
# Its profiles carry their own markup: `[a=Name]`, `[l123]`, `[url=...]`.
_NAMED_MARKUP: Final = re.compile(r"\[(?:a|l)=([^\]]*)\]")
_MARKUP: Final = re.compile(r"\[/?(?:[armlbiu]=?[0-9]*|url(?:=[^\]]*)?)\]")
_INFO: Final = ProviderInfo(
    key="discogs",
    label="Discogs",
    kinds=(
        RecordKind(key="release", label="Releases"),
        RecordKind(key="master", label="Albums"),
        RecordKind(key="artist", label="Artists"),
        RecordKind(key="label", label="Record labels"),
    ),
    needs_api_key=True,
    # Pictures are restricted data under its terms: shown live, not kept.
    pictures_saveable=False,
    attribution=(
        "Data provided by Discogs. This application uses Discogs' API but is not "
        + "affiliated with, sponsored or endorsed by Discogs. 'Discogs' is a "
        + "trademark of Zink Media, LLC."
    ),
    website=SITE_URL,
    search_hint="Or search by barcode or catalogue number, or paste a Discogs link.",
    field_names=FIELD_NAMES,
)


class DiscogsProvider:
    """Searches Discogs and reads one record over the outbound client."""

    def __init__(self, http: OutboundHttp, token: str | None) -> None:
        """Initialise with the outbound client and the owner's access token, if set."""
        self._http = http.for_service(OutboundService.DISCOGS)
        self._token = token
        self._wait: int | None = None

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """Whether a token is set."""
        return bool(self._token)

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` matching `text`, from `offset` on.

        A pasted address, `release/249504` or `[r249504]` finds that one record. A
        release is also found by its barcode; other words are searched as Discogs
        searches them, which covers titles, artists and catalogue numbers.
        """
        _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        offset = max(offset, 0)
        reference = parse_discogs_reference(query)
        if reference is not None:
            if offset or reference.kind != kind:
                return []
            return await self._by_number(kind, reference.id)
        digits = re.sub(r"[ -]", "", query)
        wanted = (
            {"barcode": digits}
            if kind == "release" and _BARCODE.fullmatch(digits)
            else {"q": query}
        )
        return await self._matches(kind, wanted, min(max(limit, 1), _MAX_LIMIT), offset)

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return a record by its Discogs number, or a release by its barcode.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        known = dict(identifier.partition(":")[::2] for identifier in identifiers)
        number = known.get(f"discogs{kind}", "")
        if _RECORD_ID.fullmatch(number) and (
            own := await self._by_number(kind, number)
        ):
            return own
        barcode = known.get("barcode", "").lstrip("0")
        if kind != "release" or not barcode:
            return []
        if not _BARCODE.fullmatch(barcode.zfill(8)):
            return []
        return await self._matches(kind, {"barcode": barcode.zfill(8)}, 1, 0)

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with its fields named as other music is.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If Discogs cannot be reached or read.
        """
        _require_kind(kind)
        body = await self._record_body(kind, external_id)
        fields = _FIELDS[kind](body)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=fields,
            identifiers=_identifiers(kind, external_id, fields),
            image=_cover(body),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record `external_id` and the records Discogs links to it.

        Raises:
            NotFoundError: If the id is not one, or there is no such record.
            ProviderUnavailableError: If Discogs cannot be reached or read.
        """
        _require_kind(kind)
        body = await self._record_body(kind, external_id)
        fields = _FIELDS[kind](body)
        found = _record_candidate(kind, body)
        if found is None:
            raise _unreadable("record has no number or title")
        return SourceRecord(
            record=replace(found, identifiers=_identifiers(kind, external_id, fields)),
            summary=_string(fields.get("biography")),
            related=tuple(group for group in _related(kind, body) if group.records),
        )

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture at the signed path `ref`, never sending the token.

        Raises:
            NotFoundError: If `ref` is not a picture path, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        if len(ref) > MAX_PICTURE_REF or not _PICTURE_REF.fullmatch(ref):
            raise NotFoundError("Discogs has no such picture.")
        try:
            response = await checked_get(
                self._http,
                _PICTURE_PREFIX + ref.replace("~", "/"),
                host=_PICTURE_HOST,
                max_bytes=MAX_LARGE_PICTURE_BYTES,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"picture {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("Discogs has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(
            content_type=content_type, data=response.body, max_age=_PICTURE_AGE
        )

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same picture: a signed address has one size.

        Raises:
            NotFoundError: If `ref` is not a picture path, or there is no such picture.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        return await self.image(ref)

    async def _matches(
        self, kind: str, wanted: Mapping[str, str], size: int, offset: int
    ) -> list[Candidate]:
        """A window of the search, in one request.

        A lookup is counted once against the rate, so it must not send two: the page
        size is the smallest that puts the whole window on one page.
        """
        last = offset + size - 1
        per_page = next(
            (n for n in range(size, _MAX_PAGE_SIZE) if offset // n == last // n),
            _MAX_PAGE_SIZE,
        )
        response = await self._get(
            "/database/search",
            {
                **wanted,
                "type": kind,
                "per_page": per_page,
                "page": offset // per_page + 1,
            },
        )
        start = offset % per_page
        docs = _list(_body(response).get("results"))[start : start + size]
        found = (_result(kind, doc) for doc in docs)
        return [candidate for candidate in found if candidate is not None]

    async def _by_number(self, kind: str, number: str) -> list[Candidate]:
        """The record with this number as a list of one, or none when there is none."""
        try:
            body = await self._record_body(kind, number)
        except NotFoundError:
            return []
        found = _record_candidate(kind, body)
        return [found] if found else []

    async def _record_body(self, kind: str, external_id: str) -> dict[str, object]:
        msg = f"Discogs has no {kind} '{external_id}'."
        if not _RECORD_ID.fullmatch(external_id):
            raise NotFoundError(msg)
        response = await self._get(f"/{kind}s/{external_id}", {}, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError(msg)
        return _body(response)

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
            response = await checked_get(
                self._http,
                f"{BASE_URL}{path}",
                host=_HOST,
                headers={
                    "Authorization": f"Discogs token={self._token}",
                    "Accept": "application/json",
                },
                params=params,
                max_bytes=MAX_BODY_BYTES,
                also_return=(HTTPStatus.NOT_FOUND,) if missing_ok else (),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"get {path}") from exc
        # Discogs counts by address, so others here may have used the allowance.
        if response.headers.get(_REMAINING) == "0":
            self._wait = _RATE_WINDOW
        return response

    def take_wait(self) -> int | None:
        """A whole rate window once Discogs says none of this one is left."""
        wait, self._wait = self._wait, None
        return wait


def _wait_after(problem: ReplyProblem) -> int | None:
    """How long to stay quiet when Discogs refuses without saying: its rate window."""
    return _RATE_WINDOW if problem is ReplyProblem.RATE_LIMITED else None


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "discogs request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    if exc.status == HTTPStatus.UNAUTHORIZED:
        return ProviderUnavailableError(_BAD_TOKEN, failure=SourceFailure.KEY_REJECTED)
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after or _wait_after(exc.problem),
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("discogs reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"Discogs does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _body(response: OutboundResponse) -> dict[str, object]:
    try:
        return json_object(response)
    except OutboundReplyError as exc:
        raise _unreadable("not a json object") from exc


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _objects(value: object) -> list[dict[str, object]]:
    return [entry for entry in _list(value) if isinstance(entry, dict)]


def _string(value: object) -> str | None:
    return string_or_none(value.strip() if isinstance(value, str) else value)


def _name(value: object) -> str | None:
    """A name without the number Discogs adds to tell two of it apart."""
    name = _string(value)
    return None if name is None else _NUMBERED_NAME.sub("", name)


def _names(value: object) -> list[str]:
    """The names in a list of objects, each once."""
    found = (_name(entry.get("name")) for entry in _objects(value))
    return list(dict.fromkeys(name for name in found if name))


def _plain(value: object) -> str | None:
    """A profile without Discogs' own markup, cut where it runs long."""
    text = _string(value)
    if text is None:
        return None
    text = _MARKUP.sub("", _NAMED_MARKUP.sub(r"\1", text)).replace("\r\n", "\n")
    return _string(text[:_SUMMARY_LENGTH])


def _picture_ref(address: object) -> str | None:
    """The signed path of a picture's address, as a reference, if it is plain."""
    url = _string(address)
    if url is None or not url.startswith(_PICTURE_PREFIX):
        return None
    ref = url.removeprefix(_PICTURE_PREFIX).replace("/", "~")
    usable = len(ref) <= MAX_PICTURE_REF and _PICTURE_REF.fullmatch(ref)
    return ref if usable else None


def _cover(body: Mapping[str, object]) -> str | None:
    """A record's main picture, else its first."""
    images = _objects(body.get("images"))
    images.sort(key=lambda image: image.get("type") != "primary")
    for image in images:
        if ref := _picture_ref(image.get("uri")):
            return ref
    return None


def _page_url(kind: str, number: object) -> str:
    return f"{SITE_URL}/{kind}/{number}"


def _result(kind: str, doc: object) -> Candidate | None:
    """A search result as a candidate."""
    if not isinstance(doc, dict):
        return None
    number = whole_number(doc.get("id"))
    title = _name(doc.get("title"))
    if number is None or number <= 0 or title is None:
        return None
    formats = ", ".join(dict.fromkeys(strings(doc.get("format"))))
    made = (_string(doc.get("year")), _string(doc.get("country")), formats)
    labels = strings(doc.get("label"))
    issued = (labels[0] if labels else None, _string(doc.get("catno")))
    lines = (
        " · ".join(part for part in made if part),
        " · ".join(part for part in issued if part),
    )
    return Candidate(
        external_id=str(number),
        title=title,
        details=tuple(line for line in lines if line),
        image=_picture_ref(doc.get("thumb")),
        url=_page_url(kind, number),
        identifiers=identifiers([(f"discogs{kind}", str(number))]),
    )


def _record_candidate(kind: str, body: Mapping[str, object]) -> Candidate | None:
    """A record read by its number, as a candidate."""
    number = whole_number(body.get("id"))
    named = kind in ("artist", "label")
    title = _name(body.get("name" if named else "title"))
    if number is None or number <= 0 or title is None:
        return None
    lines: list[str | None] = []
    if not named:
        year = _year(body.get("year"))
        made = (str(year) if year else None, _string(body.get("country")))
        lines = [_credit_line(body), " · ".join(part for part in made if part)]
    return Candidate(
        external_id=str(number),
        title=title,
        details=tuple(line for line in lines if line),
        image=_cover(body),
        url=_page_url(kind, number),
    )


def _identifiers(
    kind: str, external_id: str, fields: Mapping[str, object]
) -> tuple[str, ...]:
    return identifiers(
        [(f"discogs{kind}", external_id), ("barcode", fields.get("barcode"))]
    )


def _credit_line(body: Mapping[str, object]) -> str | None:
    """The artists as the record credits them, joined as it joins them."""
    line = ""
    for credit in _objects(body.get("artists")):
        name = _string(credit.get("anv")) or _name(credit.get("name"))
        if name is None:
            continue
        join = _string(credit.get("join"))
        if join is None:
            line += f"{name}, "
        else:
            line += f"{name}{'' if join == ',' else ' '}{join} "
    return _string(line.rstrip(", "))


def _date(value: object) -> str | None:
    """`1959-08-17`, `1959-08` or `1959`: Discogs writes `00` for what is not known."""
    date = _string(value)
    return None if date is None else date.replace("-00", "")


def _year(value: object) -> int | None:
    year = whole_number(value)
    return year if year and year > 0 else None


def _tracks(body: Mapping[str, object]) -> list[dict[str, object]]:
    """The track list as rows of position, title and seconds, headings left out."""
    rows: list[dict[str, object]] = []
    for track in _objects(body.get("tracklist")):
        title = _string(track.get("title"))
        if title is None or track.get("type_") == "heading":
            continue
        row: dict[str, object] = {
            "position": _string(track.get("position")) or str(len(rows) + 1),
            "title": title,
        }
        length = clock_seconds(_string(track.get("duration")) or "")
        if length is not None:
            row["duration"] = length
        rows.append(row)
    return rows[:_MAX_TRACKS]


def _album_fields(body: Mapping[str, object]) -> dict[str, object]:
    """What a release and a master release share."""
    tracks = _tracks(body)
    return {
        "title": _string(body.get("title")) or "",
        "artists": _names(body.get("artists")),
        "artist": _credit_line(body),
        "genres": strings(body.get("genres")),
        "styles": strings(body.get("styles")),
        "track_count": len(tracks) or None,
        "tracks": tracks,
    }


def _release_fields(body: Mapping[str, object]) -> dict[str, object]:
    labels = _objects(body.get("labels"))
    numbers = (_string(entry.get("catno")) for entry in labels)
    barcodes = (
        re.sub(r"[ -]", "", _string(entry.get("value")) or "")
        for entry in _objects(body.get("identifiers"))
        if entry.get("type") == "Barcode"
    )
    formats = _objects(body.get("formats"))
    quantities = (_string(entry.get("qty")) or "" for entry in formats)
    discs = sum(int(quantity) for quantity in quantities if quantity.isdecimal())
    words = (
        word
        for entry in formats
        for word in (*strings(entry.get("descriptions")), _string(entry.get("text")))
        if word
    )
    return {
        **_album_fields(body),
        "release_date": _date(body.get("released")),
        "release_year": _year(body.get("year")),
        "country": _string(body.get("country")),
        "labels": _names(labels),
        "catalogue_numbers": list(
            dict.fromkeys(n for n in numbers if n and n.lower() != "none")
        ),
        "barcode": next((code for code in barcodes if _BARCODE.fullmatch(code)), None),
        "formats": _names(formats),
        "format_details": list(dict.fromkeys(words)),
        "disc_count": discs or None,
        "url": _page_url("release", body.get("id")),
    }


def _master_fields(body: Mapping[str, object]) -> dict[str, object]:
    return {
        **_album_fields(body),
        "first_release_year": _year(body.get("year")),
        "url": _page_url("master", body.get("id")),
    }


def _artist_fields(body: Mapping[str, object]) -> dict[str, object]:
    addresses = strings(body.get("urls"))
    return {
        "name": _name(body.get("name")) or "",
        "real_name": _string(body.get("realname")),
        "biography": _plain(body.get("profile")),
        "also_known_as": strings(body.get("namevariations"))[:_MAX_NAMES],
        "members": _names(body.get("members")),
        "homepage": addresses[0] if addresses else None,
        "url": _page_url("artist", body.get("id")),
    }


def _label_fields(body: Mapping[str, object]) -> dict[str, object]:
    addresses = strings(body.get("urls"))
    parent = body.get("parent_label")
    return {
        "name": _name(body.get("name")) or "",
        "biography": _plain(body.get("profile")),
        "parent_label": _name(parent.get("name")) if isinstance(parent, dict) else None,
        "sublabels": _names(body.get("sublabels")),
        "homepage": addresses[0] if addresses else None,
        "url": _page_url("label", body.get("id")),
    }


_FIELDS: Final = {
    "release": _release_fields,
    "master": _master_fields,
    "artist": _artist_fields,
    "label": _label_fields,
}


def _linked(kind: str, entry: Mapping[str, object]) -> Candidate | None:
    """A record another one names."""
    number = whole_number(entry.get("id"))
    name = _name(entry.get("name"))
    if number is None or number <= 0 or name is None:
        return None
    role = _string(entry.get("role"))
    return Candidate(
        external_id=str(number),
        title=name,
        details=(role,) if role else (),
        image=_picture_ref(entry.get("thumbnail_url")),
        url=_page_url(kind, number),
        identifiers=identifiers([(f"discogs{kind}", str(number))]),
        link_detail=role,
    )


def _group(key: str, label: str, kind: str, entries: object) -> RelatedRecords:
    """The records in a list, each once, in Discogs' order."""
    found: dict[str, Candidate] = {}
    for entry in _objects(entries):
        if record := _linked(kind, entry):
            found.setdefault(record.external_id, record)
    records = tuple(found.values())
    return RelatedRecords(
        key=key,
        label=label,
        kind=kind,
        records=records[:_MAX_RELATED],
        total=len(records) if len(records) > _MAX_RELATED else None,
    )


def _related(kind: str, body: Mapping[str, object]) -> list[RelatedRecords]:
    """The groups of records Discogs states are linked to this one."""
    if kind == "release":
        return [
            _group("artists", "By", "artist", body.get("artists")),
            _group("labels", "Released by", "label", body.get("labels")),
        ]
    if kind == "master":
        return [_group("artists", "By", "artist", body.get("artists"))]
    if kind == "artist":
        return [
            _group("members", "Members", "artist", body.get("members")),
            _group("groups", "Member of", "artist", body.get("groups")),
        ]
    parent = body.get("parent_label")
    return [
        _group("parent", "Part of", "label", [parent] if parent else []),
        _group("sublabels", "Sublabels", "label", body.get("sublabels")),
    ]
