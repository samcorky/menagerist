"""Wikidata as an enrichment source: people, and the ids other databases know them by.

People are found by name, by an IMDb person id or link, or by their own Wikidata id.
Only the action API of `www.wikidata.org` is used; its data is CC0. It gives no
pictures here: they are held elsewhere under licences of their own.
"""

import re
from typing import TYPE_CHECKING, Any, Final, TypeGuard

from app.modules.enrichment.adapters.providers._failures import failure_of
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
from app.modules.enrichment.domain.record_identifiers import identifiers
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
    from collections.abc import Iterable, Mapping

    from app.shared_kernel.outbound_http import OutboundHttp

BASE_URL: Final = "https://www.wikidata.org"
_HOST: Final = "www.wikidata.org"
MAX_BODY_BYTES: Final = 4_194_304
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 40
# Wikimedia asks clients to be refused while its database copies lag by more seconds.
_MAXLAG: Final = 5
_BUSY: Final = frozenset({"maxlag", "ratelimited"})
_MAX_ENTRIES: Final = 20
_HUMAN: Final = "Q5"
_PEOPLE: Final = f"haswbstatement:P31={_HUMAN}"
_ID: Final = re.compile(r"Q[1-9][0-9]{0,11}")
_TYPED_ID: Final = re.compile(
    r"(?:https?://(?:www\.)?wikidata\.org/(?:wiki|entity)/)?(Q[1-9][0-9]{0,11})/?"
)
_TYPED_IMDB: Final = re.compile(
    r"(?:https?://(?:www\.|m\.)?imdb\.com/name/)?(nm[0-9]{7,10})/?(?:\?.*)?"
)
# What the search engine would read as its own syntax.
_OPERATORS: Final = re.compile(r'[:="\\]+')
# A claim's date: a signed year, then month and day (zeroes where not known).
_TIME: Final = re.compile(r"\+([0-9]{4})-([0-9]{2})-([0-9]{2})T")
_DAY: Final = 11
_MONTH: Final = 10
_YEAR: Final = 9
_UNREACHABLE: Final = "Wikidata could not be reached just now. Try again later."
_UNREADABLE: Final = "Wikidata sent a reply Menagerist could not read."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INFO: Final = ProviderInfo(
    key="wikidata",
    label="Wikidata",
    kinds=(RecordKind(key="person", label="People"),),
    needs_api_key=False,
    attribution=(
        "Data from Wikidata, a free knowledge base, available under CC0. Wikidata "
        + "and its logo are trademarks of the Wikimedia Foundation, which does not "
        + "endorse Menagerist."
    ),
    website=BASE_URL,
    search_hint="Or paste an IMDb person link or id (nm…), or a Wikidata id (Q…).",
)

type Entity = dict[str, Any]


class WikidataProvider:
    """Searches Wikidata for people and reads their records."""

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
        """Return up to `limit` people matching `text`, from `offset` on."""
        _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        if direct := _TYPED_ID.fullmatch(query):
            found = [direct.group(1)]
        else:
            imdb = _TYPED_IMDB.fullmatch(query)
            words = (
                f"haswbstatement:P345={imdb.group(1)}"
                if imdb
                else " ".join(_OPERATORS.sub(" ", query).split())
            )
            found = await self._find(
                f"{words} {_PEOPLE}", min(max(limit, 1), _MAX_LIMIT), max(offset, 0)
            )
        entities = await self._entities(found, "labels|descriptions|claims")
        people = (entities.get(item) for item in found)
        return [_candidate(person) for person in people if _is_person(person)]

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the person `external_id`, with the places and occupations named.

        Raises:
            NotFoundError: If there is no such person.
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        person = await self._person(external_id)
        places = _references(person, "P19")[:1]
        jobs = _references(person, "P106")[:_MAX_ENTRIES]
        named = await self._entities([*places, *jobs], "labels")
        found = str(person["id"])
        fields: dict[str, object] = {
            "name": _label(person) or "",
            "description": _text(person, "descriptions"),
            "also_known_as": _aliases(person),
            "birth_date": _date(person, "P569"),
            "death_date": _date(person, "P570"),
            "birth_place": next(iter(_names(named, places)), None),
            "occupations": list(_names(named, jobs)),
            "imdb_id": next(iter(_strings(person, "P345")), None),
            "tmdb_id": next(iter(_strings(person, "P4985")), None),
            "open_library_ids": _strings(person, "P648"),
            "wikidata_id": found,
            "url": f"{BASE_URL}/wiki/{found}",
        }
        return EnrichedRecord(
            external_id=found,
            kind="person",
            fields=fields,
            identifiers=_shared_ids(person),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the person as their record's page shows them.

        Raises:
            NotFoundError: If there is no such person.
        """
        _require_kind(kind)
        person = await self._person(external_id)
        return SourceRecord(
            record=_candidate(person), summary=_text(person, "descriptions")
        )

    async def image(self, ref: str) -> ProviderImage:
        """Refuse: this source offers no pictures.

        Raises:
            NotFoundError: Always.
        """
        msg = f"Wikidata offers no picture '{ref}'."
        raise NotFoundError(msg)

    async def _person(self, external_id: str) -> Entity:
        if _ID.fullmatch(external_id):
            entities = await self._entities(
                [external_id], "labels|descriptions|aliases|claims"
            )
            # A merged record is answered under the id that survived.
            person = next(iter(entities.values()), None)
            if person is not None and _is_person(person):
                return person
        msg = f"Wikidata has no person '{external_id}'."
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
        rows = _mapping(body.get("query")).get("search")
        titles = (_mapping(row).get("title") for row in _list(rows))
        return [t for t in titles if isinstance(t, str) and _ID.fullmatch(t)]

    async def _entities(self, ids: list[str], props: str) -> dict[str, Entity]:
        """The records `ids` name, by id; nothing is asked for no ids."""
        if not ids:
            return {}
        body = await self._request(
            {
                "action": "wbgetentities",
                "ids": "|".join(dict.fromkeys(ids)),
                "props": props,
                "languages": "en",
                "languagefallback": 1,
            }
        )
        return {
            key: value
            for key, value in _mapping(body.get("entities")).items()
            if isinstance(value, dict) and "missing" not in value
        }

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
        if error := _mapping(body.get("error")):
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


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"Wikidata has no records of kind '{kind}'."
        raise UnknownRecordKindError(msg)


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _values(entity: Entity, prop: str) -> list[Any]:
    """The values stated for `prop`: preferred ones if any, never a withdrawn one."""
    claims = [_mapping(c) for c in _list(_mapping(entity.get("claims")).get(prop))]
    stated = [c for c in claims if c.get("rank") != "deprecated"]
    preferred = [c for c in stated if c.get("rank") == "preferred"]
    values = (
        _mapping(_mapping(c.get("mainsnak")).get("datavalue")).get("value")
        for c in preferred or stated
    )
    return [value for value in values if value is not None]


def _strings(entity: Entity, prop: str) -> list[str]:
    return [v for v in _values(entity, prop) if isinstance(v, str) and v]


def _references(entity: Entity, prop: str) -> list[str]:
    ids = (_mapping(v).get("id") for v in _values(entity, prop))
    return [i for i in ids if isinstance(i, str) and _ID.fullmatch(i)]


def _date(entity: Entity, prop: str) -> str | None:
    """The date as precisely as stated: a day, a month or a year, else nothing."""
    for value in _values(entity, prop):
        stated = _mapping(value)
        found = _TIME.match(str(stated.get("time")))
        precision = stated.get("precision")
        if not found or not isinstance(precision, int) or precision < _YEAR:
            continue
        year, month, day = found.groups()
        if precision >= _DAY:
            return f"{year}-{month}-{day}"
        return f"{year}-{month}" if precision == _MONTH else year
    return None


def _text(entity: Entity, part: str) -> str | None:
    value = _mapping(_mapping(entity.get(part)).get("en")).get("value")
    return value if isinstance(value, str) and value else None


def _label(entity: Entity) -> str | None:
    return _text(entity, "labels")


def _aliases(entity: Entity) -> list[str]:
    entries = _list(_mapping(entity.get("aliases")).get("en"))
    values = (_mapping(entry).get("value") for entry in entries)
    return [v for v in values if isinstance(v, str) and v][:_MAX_ENTRIES]


def _names(entities: Mapping[str, Entity], ids: Iterable[str]) -> Iterable[str]:
    for item in ids:
        if (entity := entities.get(item)) and (name := _label(entity)):
            yield name


def _is_person(entity: Entity | None) -> TypeGuard[Entity]:
    return entity is not None and _HUMAN in _references(entity, "P31")


def _shared_ids(entity: Entity) -> tuple[str, ...]:
    return identifiers(
        [
            ("wikidata", entity.get("id")),
            *(("imdb", value) for value in _strings(entity, "P345")[:1]),
        ]
    )


def _candidate(person: Entity) -> Candidate:
    found = str(person["id"])
    born, died = _date(person, "P569"), _date(person, "P570")
    lived = (
        f"born {born[:4]}, died {died[:4]}"
        if born and died
        else (f"born {born[:4]}" if born else None)
    )
    return Candidate(
        external_id=found,
        title=_label(person) or found,
        details=tuple(line for line in (_text(person, "descriptions"), lived) if line),
        url=f"{BASE_URL}/wiki/{found}",
        identifiers=_shared_ids(person),
    )
