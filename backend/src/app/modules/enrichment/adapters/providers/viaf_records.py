"""Reading VIAF's JSON: clusters of authority records, as VIAF converts them from XML.

VIAF answers in JSON that is its XML turned over, so every key carries an XML prefix
(`ns2:viafID`, `v:text`) that VIAF numbers afresh in each reply and has changed before,
a list of one is a bare value, and a value with an XML type is `{"content": ...}`.
`plain` strips the prefixes once, so nothing else reads them, and `listed` makes a
bare value a list. Everything here takes outside data and gives an empty value for
anything of the wrong shape, never an error.
"""

import re
from typing import Any, Final

_PREFIX: Final = re.compile(r"^[A-Za-z][A-Za-z0-9]*:")
# A date of birth or death as VIAF gives it: 0000 and 9999 mean nothing is known.
_DATE: Final = re.compile(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?")
_UNKNOWN_YEARS: Final = frozenset({"0000", "9999"})
# A source's own id for the record, in `SOURCE|id` form.
_SOURCE_ID: Final = re.compile(r"([A-Za-z0-9]+)\|(.+)")

Cluster = dict[str, Any]


def plain(value: object) -> Any:  # noqa: ANN401
    """`value` without the XML prefix on every key, and without XML namespaces."""
    if isinstance(value, dict):
        return {
            _PREFIX.sub("", key): plain(item)
            for key, item in value.items()
            if isinstance(key, str) and not key.startswith("xmlns")
        }
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def listed(value: object) -> list[Any]:
    """`value` as a list: XML's list of one is the bare value, and none is nothing."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def mapping(value: object) -> dict[str, Any]:
    """`value` when it is an object, otherwise an empty one."""
    return value if isinstance(value, dict) else {}


def text(value: object) -> str | None:
    """The trimmed text of a string, a number or a typed value, or None when none."""
    if isinstance(value, dict):
        return text(value.get("content"))
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, str) and (found := value.strip()):
        return found
    return None


def clusters(body: dict[str, Any]) -> list[Cluster]:
    """The clusters a search reply holds, best first."""
    reply = plain(body)
    records = mapping(mapping(reply.get("searchRetrieveResponse")).get("records"))
    found = (
        mapping(mapping(record).get("recordData")).get("VIAFCluster")
        for record in listed(records.get("record"))
    )
    return [mapping(item) for item in map(plain, found) if isinstance(item, dict)]


def cluster_of(body: dict[str, Any]) -> Cluster | None:
    """The cluster a record lookup holds, or None for any other reply."""
    found = plain(body).get("VIAFCluster")
    return found if isinstance(found, dict) and viaf_id(found) else None


def viaf_id(cluster: Cluster) -> str | None:
    """The cluster's own number."""
    found = text(cluster.get("viafID"))
    return found if found and found.isdigit() else None


def _data(cluster: Cluster, key: str) -> list[dict[str, Any]]:
    """The `data` entries under `key`: each a text and the sources that give it."""
    return [mapping(entry) for entry in listed(mapping(cluster.get(key)).get("data"))]


def _source_names(entry: dict[str, Any]) -> frozenset[str]:
    return frozenset(
        found
        for found in map(text, listed(mapping(entry.get("sources")).get("s")))
        if found
    )


def heading(cluster: Cluster) -> str | None:
    """The name the most sources agree on, as the libraries write it."""
    entries = _data(cluster, "mainHeadings")
    named = [(entry, text(entry.get("text"))) for entry in entries]
    named = [(entry, name) for entry, name in named if name]
    if not named:
        return None
    return max(named, key=lambda pair: len(_source_names(pair[0])))[1]


def headings(cluster: Cluster) -> list[str]:
    """Every heading the cluster's sources file the name under."""
    found = (text(entry.get("text")) for entry in _data(cluster, "mainHeadings"))
    return [name for name in found if name]


def occupations(cluster: Cluster) -> list[str]:
    """The occupations the Library of Congress names, in its English."""
    found = (
        text(entry.get("text"))
        for entry in _data(cluster, "occupation")
        if "LC" in _source_names(entry)
    )
    return list(dict.fromkeys(name for name in found if name))


def source_ids(cluster: Cluster) -> dict[str, str]:
    """Each source's own id for the record (`WKP` to `Q892`), the first of each."""
    sources = mapping(cluster.get("sources"))
    ids: dict[str, str] = {}
    for source in listed(sources.get("source")):
        content = text(mapping(source).get("content"))
        if content and (found := _SOURCE_ID.fullmatch(content)):
            ids.setdefault(found.group(1).upper(), found.group(2).strip())
    return ids


def date(cluster: Cluster, key: str) -> str | None:
    """A date of birth or death, as full as VIAF knows it."""
    found = text(cluster.get(key))
    if not found or not _DATE.fullmatch(found):
        return None
    return None if found[:4] in _UNKNOWN_YEARS else found


def name_type(cluster: Cluster) -> str:
    """`personal`, `corporate` or another, in lower case."""
    return (text(cluster.get("nameType")) or "").lower()


# A "see also" entry's MARC tag says what it names; 551, a place, is left out.
_RELATED_TAGS: Final = {"500": "personal", "510": "corporate"}


def see_also(cluster: Cluster) -> list[tuple[str, str, str]]:
    """The other records the libraries point to: name type, VIAF number and heading.

    Several libraries often point to one record, which is listed once. An entry with
    no VIAF number is only words, with no record to open, so it is left out.
    """
    found: dict[str, tuple[str, str, str]] = {}
    for entry in map(mapping, listed(mapping(cluster.get("x500s")).get("x500"))):
        number = text(entry.get("viafLink"))
        field = mapping(entry.get("datafield"))
        kind = _RELATED_TAGS.get(text(field.get("tag")) or "")
        if not kind or not number or not number.isdigit() or number in found:
            continue
        parts = {
            text(part.get("code")): text(part.get("content"))
            for part in map(mapping, listed(field.get("subfield")))
        }
        name = " ".join(part for part in (parts.get("a"), parts.get("b")) if part)
        if not name:
            continue
        years = parts.get("d")
        found[number] = (kind, number, f"{name}, {years}" if years else name)
    return list(found.values())
