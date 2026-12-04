"""Wikidata as an enrichment source: films, series, books and people.

Records are found by name, by an IMDb link or id, or by their own Wikidata id, and
carry the ids other databases know them by. Only the action API of `www.wikidata.org`
is used; its data is CC0. It gives no pictures here: they are held elsewhere under
licences of their own.
"""

import re
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers import wikidata_claims as claims
from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers.wikidata_fields import (
    fields_of,
    labelled,
    people_of,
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
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
    retry_after_of,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.adapters.providers.wikidata_claims import Entity
    from app.shared_kernel.outbound_http import OutboundHttp

BASE_URL: Final = "https://www.wikidata.org"
_HOST: Final = "www.wikidata.org"
MAX_BODY_BYTES: Final = 4_194_304
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# Wikimedia asks clients to be refused while its database copies lag by more seconds.
_MAXLAG: Final = 5
_BUSY: Final = frozenset({"maxlag", "ratelimited"})
# How many records one call names. Whole records run to hundreds of kilobytes, so
# fewer of those fit a reply; 50 is the most the service takes.
_WHOLE_BATCH: Final = 5
_NAME_BATCH: Final = 50


@dataclass(frozen=True, kw_only=True)
class _Kind:
    """What Wikidata calls the records of one kind, and what IMDb's ids look like."""

    noun: str
    classes: tuple[str, ...]
    imdb: re.Pattern[str] | None


def _imdb(prefix: str, path: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?:https?://(?:www\.|m\.)?imdb\.com/{path}/)?({prefix}[0-9]{{7,10}})/?(?:\?.*)?"
    )


_TITLE: Final = _imdb("tt", "title")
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
    ),
    "person": _Kind(noun="person", classes=("Q5",), imdb=_imdb("nm", "name")),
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
    attribution=(
        "Data from Wikidata, a free knowledge base, available under CC0. Wikidata "
        + "and its logo are trademarks of the Wikimedia Foundation, which does not "
        + "endorse Menagerist."
    ),
    website=BASE_URL,
    search_hint=(
        "Or paste an IMDb link or id (tt… for films and series, nm… for people), "
        + "or a Wikidata id (Q…)."
    ),
)


class WikidataProvider:
    """Searches Wikidata and reads its records."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http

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
            imdb = wanted.imdb.fullmatch(query) if wanted.imdb else None
            words = (
                f"haswbstatement:P345={imdb.group(1)}"
                if imdb
                else " ".join(_OPERATORS.sub(" ", query).split())
            )
            classes = "|".join(f"P31={item}" for item in wanted.classes)
            found = await self._find(
                f"{words} haswbstatement:{classes}",
                min(max(limit, 1), _MAX_LIMIT),
                max(offset, 0),
            )
        entities = await self._entities(found, "labels|descriptions|claims")
        records = (entities.get(item) for item in found)
        return [
            _candidate(kind, record)
            for record in records
            if record is not None and _is_a(record, wanted)
        ]

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record `external_id`, with what it refers to named.

        Raises:
            NotFoundError: If there is no such record of the kind.
            ProviderUnavailableError: If a request fails.
        """
        record = await self._record(kind, external_id)
        named = await self._entities(referenced(kind, record), "labels")
        found = str(record["id"])
        return EnrichedRecord(
            external_id=found,
            kind=kind,
            fields={
                **fields_of(kind, record, named),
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
            raise ProviderUnavailableError(
                msg, failure=failure_of(exc), retry_after=exc.retry_after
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
