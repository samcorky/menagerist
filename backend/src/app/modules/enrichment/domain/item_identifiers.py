"""The shared ids a person keeps in an item's own fields, so it can be found by them.

Only what clearly is an id: a value in a field named for one (ISBN, IMDb, Wikidata,
a manufacturer's part number),
or a link to the record's own page at IMDb or Wikidata in any field. Each is checked
as a source's would be.
"""

import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.record_identifiers import identifiers

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.modules.enrichment.domain.review import ItemSnapshot

_NAMED: Final = ("isbn", "imdb", "wikidata")
# A manufacturer's part number, in a field called that or "MPN".
_PART_NUMBER: Final = ("part number", "part_number", "mpn")
_LINKS: Final = (
    (
        "imdb",
        re.compile(
            r"https?://(?:www\.|m\.)?imdb\.com/(?:title|name)/((?:tt|nm)[0-9]+)\b.*"
        ),
    ),
    (
        "wikidata",
        re.compile(r"https?://(?:www\.)?wikidata\.org/(?:wiki|entity)/(Q[0-9]+)\b.*"),
    ),
)


def identifiers_in(item: ItemSnapshot) -> tuple[str, ...]:
    """Each shared id the item's fields hold, once."""
    return identifiers(_pairs(item))


def _pairs(item: ItemSnapshot) -> Iterator[tuple[str, str]]:
    for key, field in item.fields.items():
        held = item.attributes.get(key)
        name = f"{key} {field.label}".casefold()
        for value in held if isinstance(held, list) else [held]:
            if not isinstance(value, str):
                continue
            text = value.strip()
            for scheme, pattern in _LINKS:
                if found := pattern.fullmatch(text):
                    yield scheme, found.group(1)
            for scheme in _schemes_named(name):
                yield scheme, text


def _schemes_named(name: str) -> Iterator[str]:
    """The schemes a field's key and label name it as holding."""
    yield from (scheme for scheme in _NAMED if scheme in name)
    if any(words in name for words in _PART_NUMBER):
        yield "mpn"
