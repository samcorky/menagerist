"""Open Library as an enrichment source: books, found by ISBN, title or author.

Uses only Open Library's documented, current endpoints (`/search.json` and
`/books/{id}.json`); its Books API is marked legacy. Open Library's own field names are
returned, and a person's item type decides which they fill (#358). See
`docs/DECISIONS.md` for why a fetch takes two requests.
"""

import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import structlog

from app.modules.enrichment.domain.book_identifiers import normalise_isbn, publish_year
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
)
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://openlibrary.org"
_HOST: Final = "openlibrary.org"
MAX_BODY_BYTES: Final = 1_048_576
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 20
_MAX_SUBJECTS: Final = 20
_SEARCH_FIELDS: Final = ",".join(
    (
        "key",
        "title",
        "author_name",
        "first_publish_year",
        "editions",
        "editions.key",
        "editions.title",
        "editions.publish_year",
        "editions.cover_i",
        "editions.publisher",
        "editions.isbn",
    )
)
# An edition id is ASCII digits of a bounded length: it is the only thing put in a path.
_OLID: Final = "OL[0-9]{1,12}M"
_EDITION_ID: Final = re.compile(_OLID)
_REDIRECT_LOCATION: Final = re.compile(rf"/books/({_OLID})")
_EDITION_PATH: Final = re.compile(rf"/books/({_OLID})\.json")
_COVER_URL: Final = "https://covers.openlibrary.org/b/id/{id}-L.jpg"
# What a result shows: the medium cover, by the numeric id the search gives. The id is
# the only thing put in the address, so a reference is digits or it is not asked for.
_THUMBNAIL_URL: Final = "https://covers.openlibrary.org/b/id/{id}-M.jpg"
_COVER_REF: Final = re.compile(r"[0-9]{1,12}")
MAX_IMAGE_BYTES: Final = 1_048_576
_IMAGE_TYPES: Final = frozenset({"image/jpeg", "image/png", "image/gif"})
_UNREACHABLE: Final = "Open Library could not be reached just now. Try again later."
_UNREADABLE: Final = "Open Library sent a reply Menagerist could not read."
# Problems that mean "try again later"; the rest mean the reply was not usable.
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INFO: Final = ProviderInfo(
    key="open_library",
    label="Open Library",
    kinds=(RecordKind(key="book", label="Books"),),
    needs_api_key=False,
)


class OpenLibraryProvider:
    """Searches Open Library and fetches one edition over the outbound client."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    async def search(self, kind: str, text: str, *, limit: int = 10) -> list[Candidate]:
        """Return up to `limit` books matching an ISBN, title or author in `text`."""
        _require_book(kind)
        query = text.strip()
        if not query:
            return []
        isbn = normalise_isbn(query)
        response = await self._request(
            "/search.json",
            {
                "q": f"isbn:{isbn}" if isbn else query[:MAX_TEXT],
                "limit": min(max(limit, 1), _MAX_LIMIT),
                "fields": _SEARCH_FIELDS,
            },
        )
        docs = _body(response).get("docs")
        found = (_candidate(doc) for doc in (docs if isinstance(docs, list) else []))
        return [candidate for candidate in found if candidate is not None]

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the edition `external_id`, with its authors and subjects.

        Raises:
            NotFoundError: If the id is not an edition id, or there is no such edition.
            ProviderUnavailableError: If either of the two requests fails.
        """
        _require_book(kind)
        if not _EDITION_ID.fullmatch(external_id):
            msg = f"Open Library has no book '{external_id}'."
            raise NotFoundError(msg)
        edition, olid = await self._edition(external_id, followed=False)
        work = await self._work(olid)
        return EnrichedRecord(
            external_id=olid, kind="book", fields=_fields(edition, work, olid)
        )

    async def _edition(
        self, olid: str, *, followed: bool
    ) -> tuple[dict[str, object], str]:
        """Read an edition record, following a merge once; returns it and its id."""
        response = await self._request(f"/books/{olid}.json", missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            msg = f"Open Library has no book '{olid}'."
            raise NotFoundError(msg)
        body = _body(response)
        # An HTTP redirect to the surviving edition leaves its id in the final address.
        landed = _EDITION_PATH.fullmatch(urlsplit(response.url).path)
        olid = landed.group(1) if landed else olid
        record_type = _type_key(body)
        if record_type == "/type/delete":
            msg = f"Open Library has no book '{olid}'."
            raise NotFoundError(msg)
        if record_type == "/type/redirect":
            target = _REDIRECT_LOCATION.fullmatch(str(body.get("location", "")))
            if followed or target is None:
                raise _unreadable("bad redirect record")
            return await self._edition(target.group(1), followed=True)
        return body, olid

    async def _work(self, olid: str) -> dict[str, object]:
        """Read the work behind an edition: its authors' names and its subjects."""
        response = await self._request(
            "/search.json",
            {"q": f"edition_key:{olid}", "fields": "author_name,subject", "limit": 1},
        )
        docs = _body(response).get("docs")
        first = docs[0] if isinstance(docs, list) and docs else None
        return first if isinstance(first, dict) else {}

    async def _request(
        self,
        path: str,
        params: Mapping[str, str | int] | None = None,
        *,
        missing_ok: bool = False,
    ) -> OutboundResponse:
        """Get `path`, refusing a reply that is another host's or not a success."""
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
            raise _unavailable(exc) from exc

    async def image(self, ref: str) -> ProviderImage:
        """Return the medium cover for the cover id `ref`.

        Raises:
            NotFoundError: If `ref` is not a cover id, or there is no such cover.
            ProviderUnavailableError: If the cover cannot be fetched, or is not a
                picture.
        """
        if not _COVER_REF.fullmatch(ref):
            raise NotFoundError("Open Library has no such cover.")
        try:
            response = await checked_get(
                self._http,
                _THUMBNAIL_URL.format(id=ref),
                # Covers are served from the Internet Archive after a redirect.
                host=None,
                max_bytes=MAX_IMAGE_BYTES,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise _unavailable(exc) from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("Open Library has no such cover.")
        kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if kind not in _IMAGE_TYPES:
            raise _unreadable("cover is not a picture")
        return ProviderImage(content_type=kind, data=response.body)


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "open library request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("open library reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE)


def _require_book(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"Open Library does not search '{kind}'."
        raise UnknownRecordKindError(msg)


def _body(response: OutboundResponse) -> dict[str, object]:
    """Parse a reply as a JSON object, or say it could not be read."""
    try:
        return json_object(response)
    except OutboundReplyError as exc:
        raise _unreadable("not a json object") from exc


def _type_key(body: dict[str, object]) -> str | None:
    kind = body.get("type")
    key = kind.get("key") if isinstance(kind, dict) else None
    return key if isinstance(key, str) else None


def _strings(value: object) -> list[str]:
    """The non-empty strings in a list; anything else is an empty list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _first_string(value: object) -> str | None:
    found = _strings(value)
    return found[0] if found else None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _candidate(doc: object) -> Candidate | None:
    """A work's best edition as a candidate, or None when it lists no edition."""
    if not isinstance(doc, dict):
        return None
    editions = doc.get("editions")
    listed = editions.get("docs") if isinstance(editions, dict) else None
    edition = listed[0] if isinstance(listed, list) and listed else None
    if not isinstance(edition, dict) or not isinstance(edition.get("key"), str):
        return None
    found = _EDITION_ID.search(str(edition["key"]))
    if found is None:
        return None
    years = edition.get("publish_year")
    year = _int(years[0]) if isinstance(years, list) and years else None
    year = year or _int(doc.get("first_publish_year"))
    authors = ", ".join(_strings(doc.get("author_name"))[:2])
    who = " · ".join(part for part in (authors, str(year) if year else "") if part)
    publisher = _first_string(edition.get("publisher"))
    isbn = _display_isbn(edition.get("isbn"))
    title = edition.get("title") or doc.get("title")
    if not isinstance(title, str) or not title:
        return None
    cover = _int(edition.get("cover_i"))
    return Candidate(
        external_id=found.group(0),
        title=title,
        details=tuple(line for line in (who, publisher, isbn) if line),
        image=str(cover) if cover is not None and cover > 0 else None,
    )


def _display_isbn(value: object) -> str | None:
    """The edition's ISBN as a line, preferring the 13 digit form it lists first."""
    isbn = _first_string(value)
    return f"ISBN {isbn}" if isbn else None


def _cover_url(covers: object) -> str | None:
    """The large cover for the first real cover id (Open Library lists -1 for none)."""
    if not isinstance(covers, list):
        return None
    for cover in covers:
        identifier = _int(cover)
        if identifier is not None and identifier > 0:
            return _COVER_URL.format(id=identifier)
    return None


def _fields(
    edition: dict[str, object], work: dict[str, object], olid: str
) -> dict[str, object]:
    """Open Library's own field names; missing data is an empty list or None."""
    subtitle = edition.get("subtitle")
    date = edition.get("publish_date")
    return {
        "title": edition.get("title") if isinstance(edition.get("title"), str) else "",
        "subtitle": subtitle if isinstance(subtitle, str) and subtitle else None,
        "authors": _strings(work.get("author_name")),
        "publishers": _strings(edition.get("publishers")),
        "publish_date": date if isinstance(date, str) and date else None,
        "publish_year": publish_year(date if isinstance(date, str) else None),
        "page_count": _int(edition.get("number_of_pages")),
        "subjects": _strings(work.get("subject"))[:_MAX_SUBJECTS],
        "isbn_13": _first_string(edition.get("isbn_13")),
        "isbn_10": _first_string(edition.get("isbn_10")),
        "cover_url": _cover_url(edition.get("covers")),
        "url": f"{BASE_URL}/books/{olid}",
    }
