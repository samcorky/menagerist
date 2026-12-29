"""VIAF as an enrichment source: people and organisations, as libraries name them.

VIAF (the Virtual International Authority File, run by OCLC) joins the name authority
files of many national libraries into one cluster for each person or organisation. A
record gives the preferred name, the dates, the occupations the Library of Congress
names, and the ids other databases share (Wikidata, ISNI), so the same person is
recognised at another source. It gives no pictures. No key is needed for the reads
used here (`viaf.org/viaf/...`, with `Accept: application/json`); its data is ODC-By,
which asks for the credit shown with it.

A search asks for names only, ranked by how widely held they are, in VIAF's lighter
`BriefVIAF` form, because a whole cluster for a well-known name runs to hundreds of
kilobytes.
"""

import re
import unicodedata
from typing import TYPE_CHECKING, Final
from urllib.parse import quote

from app.modules.enrichment.adapters.providers import viaf_records as viaf
from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import PEOPLE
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
from app.modules.enrichment.domain.record_identifiers import identifier, identifiers
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

    from app.modules.enrichment.adapters.providers.viaf_records import Cluster
    from app.shared_kernel.outbound_http import OutboundHttp

BASE_URL: Final = "https://viaf.org"
_HOST: Final = "viaf.org"
# A whole cluster for a famous name is several hundred kilobytes.
MAX_BODY_BYTES: Final = 8_388_608
MAX_TEXT: Final = 200
_MAX_LIMIT: Final = 50
# A big organisation is pointed to by hundreds of names; a page lists the first.
_MAX_RELATED: Final = 50
# A VIAF number runs from a few digits to 22 for the newer ones.
_NUMBER: Final = r"[1-9][0-9]{0,21}"
# A shared id names one cluster; the lookups by id return that one or nothing.
_JSON: Final = {"Accept": "application/json"}
# Each kind is one name type of VIAF's, searched in its own index.
_NAME_TYPES: Final = {"person": "personal", "organisation": "corporate"}
_INDEXES: Final = {
    "person": "local.personalNames",
    "organisation": "local.corporateNames",
}
_VIAF_ID: Final = re.compile(
    rf"(?:https?://(?:www\.)?viaf\.org/(?:en/)?viaf/)?({_NUMBER})/?"
)
_WIKIDATA_ID: Final = re.compile(
    r"(?:https?://(?:www\.)?wikidata\.org/(?:wiki|entity)/)?(Q[1-9][0-9]{0,11})/?",
    re.IGNORECASE,
)
_ISNI: Final = re.compile(
    r"(?:https?://isni\.org/isni/)?((?:[0-9]{4}[ -]?){3}[0-9]{3}[0-9X])",
)
# What a quoted search term must not carry: it would end the quotes or escape.
_QUOTING: Final = re.compile(r'["\\]+')
# A heading ends in the years lived, as `, 1892-1973`, `, 1957-` or `, -1450`.
_YEARS: Final = re.compile(
    r",?\s*((?:[0-9]{4})?\s*-\s*(?:[0-9]{4})?(?:\.+)?|[0-9]{4})\s*$"
)
_PARENTHESIS: Final = re.compile(r"\s*\([^)]*\)")
_UNREACHABLE: Final = "VIAF could not be reached just now. Try again later."
_UNREADABLE: Final = "VIAF sent a reply Menagerist could not read."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_INFO: Final = ProviderInfo(
    key="viaf",
    label="VIAF",
    kinds=(
        RecordKind(key="person", label="People"),
        RecordKind(key="organisation", label="Organisations"),
    ),
    needs_api_key=False,
    attribution=(
        "Data from VIAF, the Virtual International Authority File run by OCLC, "
        + "available under the Open Data Commons Attribution License (ODC-By)."
    ),
    website=BASE_URL,
    search_hint="Or paste a VIAF link or number, a Wikidata id (Q…) or an ISNI.",
    field_names=PEOPLE,
)


class ViafProvider:
    """Searches VIAF and reads its clusters."""

    def __init__(self, http: OutboundHttp) -> None:
        """Initialise with the outbound client every service call goes through."""
        self._http = http.for_service(OutboundService.VIAF)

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
        """Return up to `limit` people or organisations (by `kind`) matching `text`.

        A VIAF number or link, a Wikidata id and an ISNI look the one cluster up.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        query = text.strip()[:MAX_TEXT]
        if not query:
            return []
        if shared := _shared_id(query):
            return await self.find(kind, [shared]) if offset == 0 else []
        if direct := _VIAF_ID.fullmatch(query):
            if offset > 0:
                return []
            found = await self._cluster(f"/viaf/{direct.group(1)}")
            return [_candidate(found)] if found and _is_name(found, kind) else []
        words = " ".join(_QUOTING.sub(" ", query).split())
        if not words:
            return []
        body = await self._request(
            "/viaf/search",
            {
                "query": f'{_INDEXES[kind]} all "{words}"',
                "recordSchema": "BriefVIAF",
                "sortKeys": "holdingscount",
                "maximumRecords": min(max(limit, 1), _MAX_LIMIT),
                "startRecord": max(offset, 0) + 1,
            },
        )
        names = [found for found in viaf.clusters(body) if _is_name(found, kind)]
        # VIAF matches a word anywhere in a cluster's headings (a merged work title, a
        # related name) and ranks by how widely held a name is, so a well-held name that
        # only mentions the words would lead. A name that holds every word comes first.
        wanted = _words(words)
        names.sort(key=lambda found: not _named_by(found, wanted))
        return [_candidate(found) for found in names]

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the cluster known here by any of the shared `identifiers`.

        A VIAF number is read directly; a Wikidata id or an ISNI is looked up as the
        source's own id for the record. None of the others is known here.

        Raises:
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        for known in identifiers:
            scheme, _, value = known.partition(":")
            path = _lookup_path(scheme, value)
            if path is None:
                continue
            if found := await self._cluster(path):
                return [_candidate(found)] if _is_name(found, kind) else []
        return []

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the cluster `external_id`, with the provider's own field names.

        Raises:
            NotFoundError: If there is no such person or organisation.
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        cluster = await self._named(kind, external_id)
        found = viaf.viaf_id(cluster) or external_id
        ids = viaf.source_ids(cluster)
        fields: dict[str, Any] = {
            "name": _name(cluster),
            "birth_date": viaf.date(cluster, "birthDate"),
            "death_date": viaf.date(cluster, "deathDate"),
            "occupations": viaf.occupations(cluster),
            "viaf_id": found,
            "wikidata_id": ids.get("WKP"),
            "isni": ids.get("ISNI"),
            "url": _url(found),
        }
        return EnrichedRecord(
            external_id=found,
            kind=kind,
            fields={key: value for key, value in fields.items() if value},
            identifiers=_shared_ids(cluster),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the cluster as a page shows it, with the names it points to.

        Raises:
            NotFoundError: If there is no such person or organisation.
            ProviderUnavailableError: If a request fails.
        """
        _require_kind(kind)
        cluster = await self._named(kind, external_id)
        return SourceRecord(record=_candidate(cluster), related=_related(cluster))

    async def image(self, ref: str) -> ProviderImage:
        """Refuse: this source offers no pictures.

        Raises:
            NotFoundError: Always.
        """
        msg = f"VIAF offers no picture '{ref}'."
        raise NotFoundError(msg)

    async def large_image(self, ref: str) -> ProviderImage:
        """Refuse: this source offers no pictures.

        Raises:
            NotFoundError: Always.
        """
        return await self.image(ref)

    async def _named(self, kind: str, external_id: str) -> Cluster:
        """The person or organisation (by `kind`) the number names, or not found."""
        found = (
            await self._cluster(f"/viaf/{external_id}")
            if re.fullmatch(_NUMBER, external_id)
            else None
        )
        if found is not None and _is_name(found, kind):
            return found
        msg = f"VIAF has no {kind} '{external_id}'."
        raise NotFoundError(msg)

    async def _cluster(self, path: str) -> Cluster | None:
        """The cluster at `path`, or None when VIAF has none there."""
        body = await self._request(path, {}, missing_ok=True)
        return viaf.cluster_of(body)

    async def _request(
        self, path: str, params: dict[str, str | int], *, missing_ok: bool = False
    ) -> dict[str, Any]:
        try:
            response = await checked_get(
                self._http,
                f"{BASE_URL}{path}",
                host=_HOST,
                headers=_JSON,
                params=params or None,
                max_bytes=MAX_BODY_BYTES,
            )
            return json_object(response)
        except OutboundReplyError as exc:
            if missing_ok and exc.problem is ReplyProblem.NOT_FOUND:
                return {}
            msg = _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE
            raise noted(
                ProviderUnavailableError(
                    msg, failure=failure_of(exc), retry_after=exc.retry_after
                ),
                f"get {path}",
            ) from exc


def _require_kind(kind: str) -> None:
    if kind not in _NAME_TYPES:
        msg = f"VIAF has no records of kind '{kind}'."
        raise UnknownRecordKindError(msg)


def _shared_id(query: str) -> str | None:
    """The `scheme:value` a typed Wikidata id or ISNI names, or None for words."""
    if found := _WIKIDATA_ID.fullmatch(query):
        return identifier("wikidata", found.group(1))
    if found := _ISNI.fullmatch(query):
        return identifier("isni", found.group(1))
    return None


def _words(text: str) -> list[str]:
    """The words of `text`, in lower case and without accents."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in plain if not unicodedata.combining(c)).split()


def _named_by(cluster: Cluster, wanted: list[str]) -> bool:
    """Whether one of the cluster's headings holds every word."""
    return any(
        all(word in " ".join(_words(heading)) for word in wanted)
        for heading in viaf.headings(cluster)
    )


def _lookup_path(scheme: str, value: str) -> str | None:
    """Where a shared id is looked up, or None for a scheme VIAF cannot find by."""
    if scheme == "viaf" and re.fullmatch(_NUMBER, value):
        return f"/viaf/{value}"
    source = {"wikidata": "WKP", "isni": "ISNI"}.get(scheme)
    if source is None or identifier(scheme, value) is None:
        return None
    return f"/viaf/sourceID/{quote(f'{source}|{value}', safe='')}"


def _is_name(cluster: Cluster, kind: str) -> bool:
    """Whether it names a person or organisation as `kind` asks, not a place or work."""
    return viaf.name_type(cluster) == _NAME_TYPES[kind]


def _name(cluster: Cluster) -> str:
    """The name as a person would write it: the library's heading, without its dates."""
    heading = viaf.heading(cluster) or viaf.viaf_id(cluster) or ""
    return _written(heading, personal=viaf.name_type(cluster) == "personal")[0]


def _written(heading: str, *, personal: bool) -> tuple[str, str | None]:
    """A heading as a name and the years lived, the name in the order it is said."""
    name, years = heading.strip(), None
    if found := _YEARS.search(name):
        years = found.group(1).strip().rstrip(".") or None
        name = name[: found.start()]
    # A full stop can end an initial (`J.R.R.`), so only commas are trimmed.
    name = _PARENTHESIS.sub("", name).strip(" ,") if personal else name.strip(" ,")
    family, comma, given = name.partition(",")
    if personal and comma and "," not in given and given.strip():
        name = f"{_unended(given.strip())} {family.strip()}"
    return name, years


def _unended(given: str) -> str:
    """Drop a full stop that only ends a spelt-out forename, keeping an initial's."""
    last = given.rsplit(" ", 1)[-1]
    if last.endswith(".") and len(last) > 2 and "." not in last[:-1]:
        return given[:-1]
    return given


def _shared_ids(cluster: Cluster) -> tuple[str, ...]:
    ids = viaf.source_ids(cluster)
    return identifiers(
        [
            ("viaf", viaf.viaf_id(cluster)),
            ("wikidata", ids.get("WKP")),
            ("isni", ids.get("ISNI")),
        ]
    )


def _related(cluster: Cluster) -> tuple[RelatedRecords, ...]:
    """The people and organisations the libraries' "see also" entries point to."""
    own = viaf.viaf_id(cluster)
    groups: list[RelatedRecords] = []
    for kind, label in (("organisation", "organisations"), ("person", "people")):
        found = [
            _related_candidate(number, heading, kind)
            for name_type, number, heading in viaf.see_also(cluster)
            if name_type == _NAME_TYPES[kind] and number != own
        ]
        if found:
            groups.append(
                RelatedRecords(
                    key=f"related_{label}",
                    label=f"Related {label}",
                    kind=kind,
                    records=tuple(found[:_MAX_RELATED]),
                    total=len(found) if len(found) > _MAX_RELATED else None,
                )
            )
    return tuple(groups)


def _related_candidate(number: str, heading: str, kind: str) -> Candidate:
    personal = kind == "person"
    name, years = _written(heading, personal=personal)
    return Candidate(
        external_id=number,
        title=name or heading,
        details=(years,) if years else (),
        url=_url(number),
        identifiers=identifiers([("viaf", number)]),
    )


def _url(external_id: str) -> str:
    return f"{BASE_URL}/en/viaf/{external_id}"


def _candidate(cluster: Cluster) -> Candidate:
    found = viaf.viaf_id(cluster) or ""
    personal = viaf.name_type(cluster) == "personal"
    name, years = _written(viaf.heading(cluster) or found, personal=personal)
    lines = ("Person" if personal else "Organisation", years)
    return Candidate(
        external_id=found,
        title=name or found,
        details=tuple(line for line in lines if line),
        url=_url(found),
        identifiers=_shared_ids(cluster),
    )
