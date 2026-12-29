"""Open Library as an enrichment source: books and their authors.

Books are found by ISBN, title or author; authors by name or by their `OL…A` id.

Uses only Open Library's documented, current endpoints (`/search.json` and
`/books/{id}.json`); its Books API is marked legacy. Open Library's own field names are
returned, and a person's item type decides which they fill (#358). See
`docs/DECISIONS.md` for why a fetch takes two requests.
"""

import re
from dataclasses import replace
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._values import (
    MAX_LARGE_PICTURE_BYTES,
    MAX_PICTURE_BYTES,
    first_string,
    picture_type,
    string_or_none,
    strings,
    whole_number,
)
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

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://openlibrary.org"
_HOST: Final = "openlibrary.org"
MAX_BODY_BYTES: Final = 1_048_576
MAX_TEXT: Final = 200
# A lookup asks one record more than it shows, to know whether there are more.
_MAX_LIMIT: Final = 40
_MAX_SUBJECTS: Final = 20
# How many records a group on a book's page shows, and on an author's page, which a
# prolific author fills many times over.
_RELATED_LENGTH: Final = 20
_AUTHOR_BOOKS_LENGTH: Final = 100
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
# An author id is the same, ending in A. It is also the reference to the author photo.
_AUTHOR_ID: Final = re.compile(r"OL[0-9]{1,12}A")
_AUTHOR_PHOTO_URL: Final = "https://covers.openlibrary.org/a/olid/{id}-M.jpg"
_LARGE_AUTHOR_PHOTO_URL: Final = "https://covers.openlibrary.org/a/olid/{id}-L.jpg"
_AUTHOR_SEARCH_FIELDS: Final = (
    "key,name,birth_date,death_date,top_work,work_count,alternate_names"
)
_REDIRECT_LOCATION: Final = re.compile(rf"/books/({_OLID})")
_EDITION_PATH: Final = re.compile(rf"/books/({_OLID})\.json")
_COVER_URL: Final = "https://covers.openlibrary.org/b/id/{id}-L.jpg"
# What a result shows: the medium cover, by the numeric id the search gives. The id is
# the only thing put in the address, so a reference is digits or it is not asked for.
_THUMBNAIL_URL: Final = "https://covers.openlibrary.org/b/id/{id}-M.jpg"
_COVER_REF: Final = re.compile(r"[0-9]{1,12}")
MAX_IMAGE_BYTES: Final = MAX_PICTURE_BYTES
_UNREACHABLE: Final = "Open Library could not be reached just now. Try again later."
_UNREADABLE: Final = "Open Library sent a reply Menagerist could not read."
# Problems that mean "try again later"; the rest mean the reply was not usable.
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INFO: Final = ProviderInfo(
    key="open_library",
    label="Open Library",
    kinds=(
        RecordKind(key="book", label="Books"),
        RecordKind(key="author", label="Authors"),
    ),
    needs_api_key=False,
    # Its covers are offered to be saved with an item (#364).
    pictures_saveable=True,
    attribution=(
        "Book and author data and covers come from Open Library, an open catalogue "
        + "run by the Internet Archive."
    ),
    website="https://openlibrary.org",
    search_hint="Or search by ISBN, or an author by their Open Library id (OL…A).",
    field_names=FIELD_NAMES,
)


class OpenLibraryProvider:
    """Searches Open Library and fetches one edition over the outbound client."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http.for_service(OutboundService.OPEN_LIBRARY)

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
        """Return up to `limit` books or authors matching `text`, from `offset` on.

        A book is found by ISBN, title or author; an author by name, or by pasting
        their Open Library id.
        """
        _require_kind(kind)
        query = text.strip()
        if not query:
            return []
        offset = max(offset, 0)
        if kind == "author":
            return await self._find_authors(query, limit, offset)
        isbn = normalise_isbn(query)
        words = f"isbn:{isbn}" if isbn else query[:MAX_TEXT]
        return await self._find_books(words, limit, offset)

    async def _find_books(self, words: str, limit: int, offset: int) -> list[Candidate]:
        """The best edition of each work the search `words` match."""
        response = await self._request(
            "/search.json",
            {
                "q": words,
                "limit": min(max(limit, 1), _MAX_LIMIT),
                "offset": offset,
                "fields": _SEARCH_FIELDS,
            },
        )
        docs = _body(response).get("docs")
        found = (_candidate(doc) for doc in (docs if isinstance(docs, list) else []))
        return [candidate for candidate in found if candidate is not None]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return an author by their own id, or a book by its ISBN or else its work.

        Its author search does not take another database's id (checked against the live
        service: a Wikidata, VIAF or ISNI id finds nothing, though the author's own
        record states them), so none is asked. Wikidata bridges the gap, as it finds a
        record by its Open Library id.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        known = dict(identifier.partition(":")[::2] for identifier in identifiers)
        if kind == "author":
            author = known.get("olauthor", "")
            if not _AUTHOR_ID.fullmatch(author):
                return []
            return await self._find_authors(author, 1, 0)
        if isbn := normalise_isbn(known.get("isbn", "")):
            return await self._find_books(f"isbn:{isbn}", 1, 0)
        if work := known.get("olwork"):
            return await self._find_books(f"key:/works/{work}", 1, 0)
        return []

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the edition `external_id`, with its authors and subjects.

        Raises:
            NotFoundError: If the id is not an edition id, or there is no such edition.
            ProviderUnavailableError: If either of the two requests fails.
        """
        _require_kind(kind)
        if kind == "author":
            return await self._fetch_author(external_id)
        if not _EDITION_ID.fullmatch(external_id):
            msg = f"Open Library has no book '{external_id}'."
            raise NotFoundError(msg)
        edition, olid = await self._edition(external_id, followed=False)
        work = await self._work(olid)
        fields = _fields(edition, work, olid)
        return EnrichedRecord(
            external_id=olid,
            kind="book",
            fields=fields,
            identifiers=_book_identifiers(fields, work),
            image=_cover_ref(edition.get("covers")),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return a book with its authors and more by them, or an author's books.

        A book takes three requests: the edition, its work (for the authors), and the
        first author's best-known books. An author takes two: the record and its books.

        Raises:
            NotFoundError: If the id is not one of the kind's ids, or there is no such
                record.
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        if kind == "author":
            return await self._author_record(external_id)
        if not _EDITION_ID.fullmatch(external_id):
            msg = f"Open Library has no book '{external_id}'."
            raise NotFoundError(msg)
        edition, olid = await self._edition(external_id, followed=False)
        work = await self._work(olid, fields="key,author_name,author_key,subject")
        fields = _fields(edition, work, olid)
        authors = _work_authors(work)
        related = [
            RelatedRecords(
                key="authors", label="Written by", kind="author", records=authors
            )
        ]
        if authors:
            first = authors[0]
            books, _total = await self._books_by(first.external_id, _RELATED_LENGTH)
            this_work = string_or_none(work.get("key"))
            related.append(
                RelatedRecords(
                    key="more_by",
                    label=f"More by {first.title}",
                    kind="book",
                    records=tuple(
                        book for key, book in books if key is None or key != this_work
                    ),
                )
            )
        record = Candidate(
            external_id=olid,
            title=str(fields["title"]),
            details=_book_lines(fields),
            image=_cover_ref(edition.get("covers")),
            url=f"{BASE_URL}/books/{olid}",
            identifiers=_book_identifiers(fields, work),
        )
        return SourceRecord(
            record=record,
            summary=_bio(edition.get("description")),
            related=tuple(group for group in related if group.records),
        )

    async def _author_record(self, olid: str) -> SourceRecord:
        """An author with their biography and their best-known books."""
        if not _AUTHOR_ID.fullmatch(olid):
            msg = f"Open Library has no author '{olid}'."
            raise NotFoundError(msg)
        response = await self._request(f"/authors/{olid}.json", missing_ok=True)
        body = _body(response) if response.status != HTTPStatus.NOT_FOUND else {}
        if _type_key(body) in (None, "/type/delete", "/type/redirect"):
            msg = f"Open Library has no author '{olid}'."
            raise NotFoundError(msg)
        found = _author_candidate({**body, "key": f"/authors/{olid}"})
        if found is None:
            raise _unreadable("author has no name")
        listed, found_books = await self._books_by(olid, _AUTHOR_BOOKS_LENGTH)
        books = tuple(book for _key, book in listed)
        fields = _author_fields(body, olid)
        return SourceRecord(
            record=replace(
                found,
                identifiers=identifiers(
                    [
                        ("imdb", fields.get("imdb_id")),
                        ("wikidata", fields.get("wikidata_id")),
                        ("olauthor", olid),
                        *_other_databases(body),
                    ]
                ),
            ),
            summary=_bio(body.get("bio")),
            related=(
                (
                    RelatedRecords(
                        key="books",
                        label="Books",
                        kind="book",
                        records=books,
                        total=found_books if found_books > len(books) else None,
                    ),
                )
                if books
                else ()
            ),
        )

    async def _books_by(
        self, author: str, length: int
    ) -> tuple[list[tuple[str | None, Candidate]], int]:
        """An author's first `length` books, best known first, and how many there are.

        Each comes with its work's key.
        """
        response = await self._request(
            "/search.json",
            {
                "q": f"author_key:{author}",
                "sort": "editions",
                "limit": length,
                "fields": _SEARCH_FIELDS,
            },
        )
        body = _body(response)
        docs = body.get("docs")
        listed = docs if isinstance(docs, list) else []
        counted = body.get("numFound")
        books = [
            (string_or_none(doc.get("key")), found)
            for doc in listed
            if isinstance(doc, dict) and (found := _candidate(doc)) is not None
        ]
        return books, counted if isinstance(counted, int) else len(books)

    async def _find_authors(
        self, query: str, limit: int, offset: int
    ) -> list[Candidate]:
        """Authors matching a name, or the one author whose id was pasted."""
        wanted = query.upper()
        if _AUTHOR_ID.fullmatch(wanted):
            # That author is the whole answer, so a later window has nothing.
            if offset:
                return []
            response = await self._request(f"/authors/{wanted}.json", missing_ok=True)
            if response.status == HTTPStatus.NOT_FOUND:
                return []
            found = _author_candidate({**_body(response), "key": f"/authors/{wanted}"})
            return [found] if found else []
        response = await self._request(
            "/search/authors.json",
            {
                "q": query[:MAX_TEXT],
                "limit": min(max(limit, 1), _MAX_LIMIT),
                "offset": offset,
                "fields": _AUTHOR_SEARCH_FIELDS,
            },
        )
        docs = _body(response).get("docs")
        listed = docs if isinstance(docs, list) else []
        found_all = (_author_candidate(doc) for doc in listed)
        return [candidate for candidate in found_all if candidate is not None]

    async def _fetch_author(self, olid: str) -> EnrichedRecord:
        """Read an author record."""
        if not _AUTHOR_ID.fullmatch(olid):
            msg = f"Open Library has no author '{olid}'."
            raise NotFoundError(msg)
        response = await self._request(f"/authors/{olid}.json", missing_ok=True)
        body = _body(response) if response.status != HTTPStatus.NOT_FOUND else {}
        if _type_key(body) in (None, "/type/delete", "/type/redirect"):
            msg = f"Open Library has no author '{olid}'."
            raise NotFoundError(msg)
        fields = _author_fields(body, olid)
        return EnrichedRecord(
            external_id=olid,
            kind="author",
            fields=fields,
            identifiers=identifiers(
                [
                    ("imdb", fields.get("imdb_id")),
                    ("wikidata", fields.get("wikidata_id")),
                    ("olauthor", olid),
                    *_other_databases(body),
                ]
            ),
            # The photo is read by the author's own id, so that is the reference.
            image=olid if _cover_ref(body.get("photos")) else None,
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

    async def _work(
        self, olid: str, *, fields: str = "key,author_name,subject"
    ) -> dict[str, object]:
        """Read the work behind an edition: its key, authors' names and subjects."""
        response = await self._request(
            "/search.json",
            {"q": f"edition_key:{olid}", "fields": fields, "limit": 1},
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
            raise noted(_unavailable(exc), f"get {path}") from exc

    async def image(self, ref: str) -> ProviderImage:
        """Return the medium cover for the cover id `ref`.

        Raises:
            NotFoundError: If `ref` is not a cover id, or there is no such cover.
            ProviderUnavailableError: If the cover cannot be fetched, or is not a
                picture.
        """
        return await self._cover(
            ref, _AUTHOR_PHOTO_URL, _THUMBNAIL_URL, MAX_IMAGE_BYTES
        )

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the large cover for the cover id `ref`, or the large author photo.

        Raises:
            NotFoundError: If `ref` is not a cover id, or there is no such cover.
            ProviderUnavailableError: If the cover cannot be fetched, or is not a
                picture.
        """
        return await self._cover(
            ref, _LARGE_AUTHOR_PHOTO_URL, _COVER_URL, MAX_LARGE_PICTURE_BYTES
        )

    async def _cover(
        self, ref: str, photo_url: str, cover_url: str, max_bytes: int
    ) -> ProviderImage:
        """Fetch the cover or author photo `ref` names, from the given addresses."""
        if _AUTHOR_ID.fullmatch(ref):
            url, params = photo_url.format(id=ref), {"default": "false"}
        elif _COVER_REF.fullmatch(ref):
            url, params = cover_url.format(id=ref), None
        else:
            raise NotFoundError("Open Library has no such cover.")
        try:
            response = await checked_get(
                self._http,
                url,
                params=params,
                # Covers are served from the Internet Archive after a redirect.
                host=None,
                max_bytes=max_bytes,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"cover {ref}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("Open Library has no such cover.")
        kind = picture_type(response)
        if kind is None:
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
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after,
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("open library reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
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
    year = whole_number(years[0]) if isinstance(years, list) and years else None
    year = year or whole_number(doc.get("first_publish_year"))
    authors = ", ".join(strings(doc.get("author_name"))[:2])
    who = " · ".join(part for part in (authors, str(year) if year else "") if part)
    publisher = first_string(edition.get("publisher"))
    isbn = _display_isbn(edition.get("isbn"))
    title = edition.get("title") or doc.get("title")
    if not isinstance(title, str) or not title:
        return None
    cover = whole_number(edition.get("cover_i"))
    return Candidate(
        external_id=found.group(0),
        title=title,
        details=tuple(line for line in (who, publisher, isbn) if line),
        image=str(cover) if cover is not None and cover > 0 else None,
        url=f"{BASE_URL}/books/{found.group(0)}",
        identifiers=identifiers(
            [
                *(("isbn", isbn) for isbn in strings(edition.get("isbn"))),
                ("olwork", doc.get("key")),
            ]
        ),
    )


def _author_candidate(doc: object) -> Candidate | None:
    """An author, from a search result or a record, as a candidate."""
    if not isinstance(doc, dict):
        return None
    found = _AUTHOR_ID.search(str(doc.get("key", "")))
    name = string_or_none(doc.get("name"))
    if found is None or name is None:
        return None
    born = publish_year(string_or_none(doc.get("birth_date")))
    died = publish_year(string_or_none(doc.get("death_date")))
    if born and died:
        lifespan: str | None = f"{born} to {died}"
    else:
        lifespan = f"born {born}" if born else None
    works = whole_number(doc.get("work_count"))
    top = string_or_none(doc.get("top_work"))
    known = " · ".join(
        part
        for part in (
            f"Known for {top}" if top else "",
            f"{works} works" if works else "",
        )
        if part
    )
    return Candidate(
        external_id=found.group(0),
        title=name,
        details=tuple(line for line in (lifespan, known) if line),
        image=found.group(0),
        url=f"{BASE_URL}/authors/{found.group(0)}",
        identifiers=identifiers([("olauthor", found.group(0))]),
    )


def _bio(value: object) -> str | None:
    """A biography: Open Library gives plain text, or an object holding it."""
    if isinstance(value, dict):
        value = value.get("value")
    return string_or_none(value)


def _remote_id(record: dict[str, object], name: str) -> str | None:
    """The author's number in another database, from `remote_ids`."""
    remote = record.get("remote_ids")
    return string_or_none(remote.get(name)) if isinstance(remote, dict) else None


def _other_databases(record: dict[str, object]) -> list[tuple[str, str | None]]:
    """The author's numbers at the authority files and MusicBrainz, as shared ids."""
    return [
        (scheme, _remote_id(record, name))
        for scheme, name in (
            ("viaf", "viaf"),
            ("isni", "isni"),
            ("mbartist", "musicbrainz"),
        )
    ]


def _author_fields(record: dict[str, object], olid: str) -> dict[str, object]:
    """Open Library's own field names for an author."""
    born = string_or_none(record.get("birth_date"))
    died = string_or_none(record.get("death_date"))
    return {
        "name": string_or_none(record.get("name")) or "",
        "personal_name": string_or_none(record.get("personal_name")),
        "alternate_names": strings(record.get("alternate_names"))[:10],
        "birth_date": born,
        "birth_year": publish_year(born),
        "death_date": died,
        "death_year": publish_year(died),
        "bio": _bio(record.get("bio")),
        # The same person under other databases' numbers, so one found elsewhere (a
        # film actor who also wrote a book) can be recognised as the same person.
        "imdb_id": _remote_id(record, "imdb"),
        "wikidata_id": _remote_id(record, "wikidata"),
        "url": f"{BASE_URL}/authors/{olid}",
    }


def _display_isbn(value: object) -> str | None:
    """The edition's ISBN as a line, preferring the 13 digit form it lists first."""
    isbn = first_string(value)
    return f"ISBN {isbn}" if isbn else None


def _cover_url(covers: object) -> str | None:
    """The large cover for the first real cover id (Open Library lists -1 for none)."""
    if not isinstance(covers, list):
        return None
    for cover in covers:
        identifier = whole_number(cover)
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
        "authors": strings(work.get("author_name")),
        "publishers": strings(edition.get("publishers")),
        "publish_date": date if isinstance(date, str) and date else None,
        "publish_year": publish_year(date if isinstance(date, str) else None),
        "page_count": whole_number(edition.get("number_of_pages")),
        "subjects": strings(work.get("subject"))[:_MAX_SUBJECTS],
        "isbn_13": first_string(edition.get("isbn_13")),
        "isbn_10": first_string(edition.get("isbn_10")),
        "cover_url": _cover_url(edition.get("covers")),
        "url": f"{BASE_URL}/books/{olid}",
    }


def _work_authors(work: dict[str, object]) -> tuple[Candidate, ...]:
    """The work's authors, by the names and ids its search result lists side by side."""
    names = strings(work.get("author_name"))
    keys = strings(work.get("author_key"))
    found = (
        _author_candidate({"key": f"/authors/{key}", "name": name})
        for key, name in zip(keys, names, strict=False)
    )
    return tuple(author for author in found if author is not None)


def _book_lines(fields: dict[str, object]) -> tuple[str, ...]:
    """A book's lines, as a search result words them: who and when, publisher, ISBN."""
    authors = ", ".join(strings(fields.get("authors"))[:2])
    year = fields.get("publish_year")
    who = " · ".join(part for part in (authors, str(year) if year else "") if part)
    publisher = first_string(fields.get("publishers"))
    isbn = fields.get("isbn_13") or fields.get("isbn_10")
    lines = (who, publisher, f"ISBN {isbn}" if isbn else None)
    return tuple(line for line in lines if line)


def _cover_ref(covers: object) -> str | None:
    """The first real cover id, as the reference `image` reads."""
    if not isinstance(covers, list):
        return None
    for cover in covers:
        identifier = whole_number(cover)
        if identifier is not None and identifier > 0:
            return str(identifier)
    return None


def _book_identifiers(
    fields: dict[str, object], work: dict[str, object]
) -> tuple[str, ...]:
    """An edition's ISBN, and the work it is an edition of."""
    return identifiers(
        [
            ("isbn", fields.get("isbn_13")),
            ("isbn", fields.get("isbn_10")),
            ("olwork", work.get("key")),
        ]
    )
