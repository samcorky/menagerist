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
    "series": ("show", "franchise"),
    "season_number": ("season",),
    "episode_number": ("episode",),
    "air_date": ("aired", "first aired"),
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
MUSIC: Final[Mapping[str, tuple[str, ...]]] = {
    "labels": ("record label",),
    "catalogue_numbers": ("catalog number", "catalog no", "catalogue no", "cat no"),
    "tracks": ("track list", "tracklist", "track listing"),
    "track_count": ("tracks", "number of tracks"),
    "formats": ("media",),
    "release_type": ("type",),
    "formed": ("founded", "started"),
    "disbanded": ("ended", "split"),
}
GAMES: Final[Mapping[str, tuple[str, ...]]] = {
    "platforms": ("console", "system"),
    "developers": ("developed by", "studio"),
    "publishers": ("published by",),
    "age_ratings": ("certificate", "pegi"),
}
# Electronic parts, by DigiKey's names for a part's parameters.
PARTS: Final[Mapping[str, tuple[str, ...]]] = {
    "manufacturer_part_number": ("part number", "mpn"),
    "voltage_rated": ("voltage",),
    "power_watts": ("power rating", "power"),
    "package_case": ("package",),
    "datasheet": ("data sheet",),
}
FIELD_NAMES: Final[Mapping[str, tuple[str, ...]]] = {
    **PEOPLE,
    **WORKS,
    **MUSIC,
    **GAMES,
    **PARTS,
}
