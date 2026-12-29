"""Wikidata as an enrichment source: films, series, books and people.

Records are found by name, by their own Wikidata id, or by the id or address another
source knows them by, and carry those ids. Only the action API of `www.wikidata.org`
is used; its data is CC0. It gives no pictures here: they are held elsewhere under
licences of their own.
"""

import re
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers import wikidata_claims as claims
from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers.wikidata_fields import (
    PERSON_AUTHORITIES,
    fields_of,
    labelled,
    people_of,
    places,
    referenced,
    shared_ids,
    year_line,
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
from app.modules.enrichment.domain.source_health import SourceFailure
from app.modules.enrichment.domain.tmdb_identifiers import parse_tmdb_reference
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
    retry_after_of,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.modules.enrichment.adapters.providers.wikidata_claims import Entity
    from app.shared_kernel.outbound_http import OutboundHttp

BASE_URL: Final = "https://www.wikidata.org"
_HOST: Final = "www.wikidata.org"
MAX_BODY_BYTES: Final = 4_194_304
# How many areas out from a place are named before its country.
_AREA_LEVELS: Final = 4
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# A shared id names one record; a few allow for a source that files it twice.
_MAX_FOUND: Final = 3
# Wikimedia asks clients to be refused while its database copies lag by more seconds.
_MAXLAG: Final = 5
_BUSY: Final = frozenset({"maxlag", "ratelimited"})
# How many records one call names. Whole records run to hundreds of kilobytes, so
# fewer of those fit a reply; 50 is the most the service takes.
_WHOLE_BATCH: Final = 5
_NAME_BATCH: Final = 50


@dataclass(frozen=True, kw_only=True)
class _Kind:
    """What Wikidata calls the records of one kind, and how other sources name them.

    `tmdb` is the statement holding TMDB's number, and `open_library` the pattern of
    the id or address Open Library knows the record by.
    """

    noun: str
    classes: tuple[str, ...]
    imdb: re.Pattern[str] | None
    tmdb: str | None = None
    open_library: re.Pattern[str] | None = None


def _imdb(prefix: str, path: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?:https?://(?:www\.|m\.)?imdb\.com/{path}/)?({prefix}[0-9]{{7,10}})/?(?:\?.*)?"
    )


_TITLE: Final = _imdb("tt", "title")


def _open_library(letter: str, path: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?:(?:https?://)?(?:www\.)?openlibrary\.org/{path}/)?"
        + rf"(OL[0-9]{{1,12}}{letter})(?:/.*)?"
    )


# Wikidata files a record under the narrowest class, and the search cannot follow
# subclasses, so each class commonly used is named.
_KINDS: Final = {
    "movie": _Kind(
        noun="film",
        classes=(
            "Q11424",  # film
            "Q24869",  # feature film
            "Q202866",  # animated film
            "Q29168811",  # animated feature film
            "Q20650540",  # anime film
            "Q506240",  # television film
            "Q98807719",  # animated television film
            "Q24862",  # short film
            "Q93204",  # documentary film
        ),
        imdb=_TITLE,
        tmdb="P4947",
    ),
    "tv": _Kind(
        noun="series",
        classes=(
            "Q5398426",  # television series
            "Q1259759",  # miniseries
            "Q581714",  # animated series
            "Q117467246",  # animated television series
            "Q63952888",  # anime television series
        ),
        imdb=_TITLE,
        tmdb="P4983",
    ),
    "book": _Kind(
        noun="book",
        classes=(
            "Q7725634",  # literary work
            "Q47461344",  # written work
            "Q8261",  # novel
            "Q571",  # book
        ),
        imdb=None,
        open_library=_open_library("W", "works"),
    ),
    "person": _Kind(
        noun="person",
        # People, and the groups MusicBrainz and others call an artist too.
        classes=(
            "Q5",  # human
            "Q215380",  # musical group
            "Q5741069",  # rock band
            "Q2088357",  # musical ensemble
        ),
        imdb=_imdb("nm", "name"),
        tmdb="P4985",
        open_library=_open_library("A", "authors"),
    ),
}
_TYPED_ID: Final = re.compile(
    r"(?:https?://(?:www\.)?wikidata\.org/(?:wiki|entity)/)?(Q[1-9][0-9]{0,11})/?"
)
# What the search engine would read as its own syntax.
_OPERATORS: Final = re.compile(r'[:="\\|]+')
_UNREACHABLE: Final = "Wikidata could not be reached just now. Try again later."
_UNREADABLE: Final = "Wikidata sent a reply Menagerist could not read."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INFO: Final = ProviderInfo(
    key="wikidata",
    label="Wikidata",
    kinds=(
        RecordKind(key="movie", label="Films"),
        RecordKind(key="tv", label="TV series"),
        RecordKind(key="book", label="Books"),
        RecordKind(key="person", label="People"),
    ),
    needs_api_key=False,
    # Its pictures are Wikimedia Commons files, whose licences let them be copied as
    # long as the credit stays with the copy, which a saved picture keeps.
    pictures_saveable=True,
    attribution=(
        "Data from Wikidata, a free knowledge base, available under CC0. Wikidata "
        + "and its logo are trademarks of the Wikimedia Foundation, which does not "
        + "endorse Menagerist."
    ),
    website=BASE_URL,
    search_hint=(
        "Or paste an IMDb, TMDB or Open Library link, an IMDb id (tt… or nm…) "
        + "or a Wikidata id (Q…)."
    ),
    field_names=FIELD_NAMES,
)


class WikidataProvider:
    """Searches Wikidata and reads its records."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http.for_service(OutboundService.WIKIDATA)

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
        """Return up to `limit` records of `kind` matching `text`, from `offset` on."""
        wanted = _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        if direct := _TYPED_ID.fullmatch(query):
            found = [direct.group(1)]
        else:
            tmdb = parse_tmdb_reference(query)
            if tmdb and tmdb.exact and wanted.tmdb and tmdb.kind not in (None, kind):
                # TMDB numbers each kind separately: this is another kind's record.
                return []
            statement = _statement(wanted, query)
            words = (
                f"haswbstatement:{statement}"
                if statement
                else " ".join(_OPERATORS.sub(" ", query).split())
            )
            found = await self._find(
                _search_words(wanted, words),
                min(max(limit, 1), _MAX_LIMIT),
                max(offset, 0),
            )
        return await self._candidates(kind, wanted, found)

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the records of `kind` holding any of the ids.

        A Wikidata id is read directly; other databases' ids are searched for as
        statements, all at once.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        wanted = _require_kind(kind)
        known = [identifier.partition(":")[::2] for identifier in identifiers]
        if own := [value for scheme, value in known if scheme == "wikidata"]:
            return await self._candidates(kind, wanted, own[:1])
        statements = [
            statement
            for scheme, value in known
            if (statement := _shared_statement(kind, wanted, scheme, value))
        ]
        if not statements:
            return []
        words = f"haswbstatement:{'|'.join(statements)}"
        found = await self._find(_search_words(wanted, words), _MAX_FOUND, 0)
        return await self._candidates(kind, wanted, found)

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with what it refers to named.

        Raises:
            NotFoundError: If there is no such record of the kind.
            ProviderUnavailableError: If a request fails.
        """
        record = await self._record(kind, external_id)
        located = places(kind, record)
        named = await self._entities(
            [item for item in referenced(kind, record) if item not in located],
            "labels",
        )
        named |= await self._entities(located, "labels|claims")
        full_names, countries = await self._full_names(located, named)
        found = str(record["id"])
        return EnrichedRecord(
            external_id=found,
            kind=kind,
            fields={
                **fields_of(kind, record, named, full_names, countries),
                "wikidata_id": found,
                "url": f"{BASE_URL}/wiki/{found}",
            },
            identifiers=shared_ids(kind, record),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record as its page shows it, with the people behind it.

        Raises:
            NotFoundError: If there is no such record of the kind.
            ProviderUnavailableError: If a request fails.
        """
        record = await self._record(kind, external_id)
        groups = people_of(kind, record)
        everyone = [item for _, _, ids in groups for item in ids]
        named = await self._entities(everyone, "labels|descriptions")
        related = (
            RelatedRecords(
                key=key,
                label=label,
                kind="person",
                records=tuple(_related(person) for person in labelled(named, ids)),
            )
            for key, label, ids in groups
        )
        return SourceRecord(
            record=_candidate(kind, record),
            summary=claims.text(record, "descriptions"),
            related=tuple(group for group in related if group.records),
        )

    async def image(self, ref: str) -> ProviderImage:
        """Refuse: this source offers no pictures.

        Raises:
            NotFoundError: Always.
        """
        msg = f"Wikidata offers no picture '{ref}'."
        raise NotFoundError(msg)

    async def large_image(self, ref: str) -> ProviderImage:
        """Refuse: this source offers no pictures.

        Raises:
            NotFoundError: Always.
        """
        return await self.image(ref)

    async def _candidates(
        self, kind: str, wanted: _Kind, ids: list[str]
    ) -> list[Candidate]:
        """Those of the records `ids` name that are of the kind, as results."""
        entities = await self._entities(ids, "labels|descriptions|claims")
        records = (entities.get(item) for item in ids)
        return [
            _candidate(kind, record)
            for record in records
            if record is not None and _is_a(record, wanted)
        ]

    async def _record(self, kind: str, external_id: str) -> Entity:
        wanted = _require_kind(kind)
        if claims.ITEM_ID.fullmatch(external_id):
            entities = await self._entities(
                [external_id], "labels|descriptions|aliases|claims"
            )
            # A merged record is answered under the id that survived.
            record = next(iter(entities.values()), None)
            if record is not None and _is_a(record, wanted):
                return record
        msg = f"Wikidata has no {wanted.noun} '{external_id}'."
        raise NotFoundError(msg)

    async def _find(self, words: str, limit: int, offset: int) -> list[str]:
        body = await self._request(
            {
                "action": "query",
                "list": "search",
                "srsearch": words,
                "srnamespace": 0,
                "srprop": "",
                "srlimit": limit,
                "sroffset": offset,
            }
        )
        rows = claims.mapping(body.get("query")).get("search")
        titles = (claims.mapping(row).get("title") for row in claims.as_list(rows))
        return [t for t in titles if isinstance(t, str) and claims.ITEM_ID.fullmatch(t)]

    async def _entities(self, ids: list[str], props: str) -> dict[str, Entity]:
        """The records `ids` name, by id; nothing is asked for no ids."""
        size = _WHOLE_BATCH if "claims" in props else _NAME_BATCH
        found: dict[str, Entity] = {}
        for batch in batched(dict.fromkeys(ids), size, strict=False):
            body = await self._request(
                {
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "props": props,
                    "languages": "en",
                    "languagefallback": 1,
                }
            )
            found.update(
                (key, value)
                for key, value in claims.mapping(body.get("entities")).items()
                if isinstance(value, dict) and "missing" not in value
            )
        return found

    async def _full_names(
        self, places: list[str], named: Mapping[str, Entity]
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Each place's name followed by what it lies in, and its country's name."""
        chains: dict[str, list[str]] = {}
        for item in places:
            if place := named.get(item):
                chains[item] = await self._lies_in(place)
        outer = await self._entities(
            [item for chain in chains.values() for item in chain], "labels"
        )
        full, countries = {}, {}
        for item, chain in chains.items():
            entities = [named[item], *(outer[i] for i in chain if i in outer)]
            parts = dict.fromkeys(filter(None, map(claims.label, entities)))
            full[item] = ", ".join(parts)
            country = claims.present(named[item], "P17")[:1]
            if country and country[0] in outer:
                countries[item] = str(claims.label(outer[country[0]]) or "")
        return full, countries

    async def _lies_in(self, place: Entity) -> list[str]:
        """The areas `place` is in now, the nearest first, ending with the country."""
        country = claims.present(place, "P17")[:1]
        chain: list[str] = []
        parent = claims.present(place, "P131")[:1]
        while parent and parent != country and len(chain) < _AREA_LEVELS:
            if parent[0] in chain:
                break
            chain.extend(parent)
            # Only the one statement: a state's or country's whole record is huge.
            body = await self._request(
                {"action": "wbgetclaims", "entity": parent[0], "property": "P131"}
            )
            parent = claims.present(body, "P131")[:1]
        return chain + country

    async def _request(self, params: Mapping[str, str | int]) -> dict[str, object]:
        try:
            response = await checked_get(
                self._http,
                f"{BASE_URL}/w/api.php",
                host=_HOST,
                params={**params, "format": "json", "maxlag": _MAXLAG},
                max_bytes=MAX_BODY_BYTES,
            )
            body = json_object(response)
        except OutboundReplyError as exc:
            msg = _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE
            raise noted(
                ProviderUnavailableError(
                    msg, failure=failure_of(exc), retry_after=exc.retry_after
                ),
                f"api {params.get('action')}",
            ) from exc
        if error := claims.mapping(body.get("error")):
            # The API reports its errors inside a successful reply.
            if error.get("code") in _BUSY:
                raise ProviderUnavailableError(
                    _UNREACHABLE,
                    failure=SourceFailure.RATE_LIMITED,
                    retry_after=retry_after_of(response),
                )
            raise ProviderUnavailableError(
                _UNREADABLE, failure=SourceFailure.UNREADABLE
            )
        return body


def _require_kind(kind: str) -> _Kind:
    if wanted := _KINDS.get(kind):
        return wanted
    msg = f"Wikidata has no records of kind '{kind}'."
    raise UnknownRecordKindError(msg)


def _statement(kind: _Kind, query: str) -> str | None:
    """The statement an id or link from another source names, or None for words."""
    if kind.imdb and (found := kind.imdb.fullmatch(query)):
        return f"P345={found.group(1)}"
    if kind.open_library and (found := kind.open_library.fullmatch(query)):
        return f"P648={found.group(1)}"
    tmdb = parse_tmdb_reference(query)
    if kind.tmdb and tmdb and tmdb.exact:
        return f"{kind.tmdb}={tmdb.id}"
    return None


def _search_words(kind: _Kind, words: str) -> str:
    """`words` searched among the records of the kind only."""
    classes = "|".join(f"P31={item}" for item in kind.classes)
    return f"{words} haswbstatement:{classes}"


def _shared_statement(kind: str, wanted: _Kind, scheme: str, value: str) -> str | None:
    """The statement a shared id is held as, or None when it cannot name the kind.

    An ISBN is not searched: Wikidata holds it on an edition, not the work, as text
    with hyphens that only an exact match finds (checked live: the digits alone find
    nothing), and writing them in the right places takes the ISBN registry ranges.
    """
    if scheme == "imdb" and wanted.imdb and wanted.imdb.fullmatch(value):
        return f"P345={value}"
    if wanted.tmdb and scheme == f"tmdb{kind}":
        return f"{wanted.tmdb}={value}"
    if kind == "person" and (prop := PERSON_AUTHORITIES.get(scheme)):
        return f"{prop}={value}"
    open_library = {"book": "olwork", "person": "olauthor"}.get(kind)
    return f"P648={value}" if scheme == open_library else None


def _is_a(record: Entity, kind: _Kind) -> bool:
    return not set(kind.classes).isdisjoint(claims.references(record, "P31"))


def _candidate(kind: str, record: Entity) -> Candidate:
    found = str(record["id"])
    lines = (claims.text(record, "descriptions"), year_line(kind, record))
    return Candidate(
        external_id=found,
        title=claims.label(record) or found,
        details=tuple(line for line in lines if line),
        url=f"{BASE_URL}/wiki/{found}",
        identifiers=shared_ids(kind, record),
    )


def _related(person: Entity) -> Candidate:
    """A person behind a record, from their name and description alone."""
    found = str(person["id"])
    description = claims.text(person, "descriptions")
    return Candidate(
        external_id=found,
        title=claims.label(person) or found,
        details=(description,) if description else (),
        url=f"{BASE_URL}/wiki/{found}",
        identifiers=(f"wikidata:{found}",),
    )
