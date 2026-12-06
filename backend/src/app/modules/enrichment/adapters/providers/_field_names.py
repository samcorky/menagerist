"""What the fields the sources share names for are usually called on an item.

Only another wording belongs here: the singular and plural are matched without it,
and nothing is ever proposed for tags.
"""

from collections.abc import Mapping  # noqa: TC003
from typing import Final

_BORN: Final = ("birthday", "born", "birth date", "date of birth")
_DIED: Final = ("deathday", "died", "death date", "date of death")
_BIRTH_PLACE: Final = ("birthplace", "birth place", "place of birth")

PEOPLE: Final[Mapping[str, tuple[str, ...]]] = {
    "birthday": _BORN,
    "birth_date": _BORN,
    "deathday": _DIED,
    "death_date": _DIED,
    "birth_place": _BIRTH_PLACE,
    "place_of_birth": _BIRTH_PLACE,
    "also_known_as": ("alias", "other name"),
    "biography": ("bio",),
}
WORKS: Final[Mapping[str, tuple[str, ...]]] = {
    "authors": ("written by",),
    "directors": ("directed by",),
    "creators": ("created by",),
    "runtime": ("length", "duration", "running time"),
    "release_date": ("released",),
    "release_year": ("year", "released"),
    "publish_date": ("published", "publication date"),
    "publish_year": ("year", "published", "year published"),
    "first_publish_date": ("first published",),
    "first_publish_year": ("year", "first published"),
    "page_count": ("pages", "number of pages"),
    "isbn_13": ("isbn",),
    "isbn_10": ("isbn",),
}
FIELD_NAMES: Final[Mapping[str, tuple[str, ...]]] = {**PEOPLE, **WORKS}
