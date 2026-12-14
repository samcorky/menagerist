"""What each kind of Wikidata record gives as fields, and who is behind it.

Where another source has a field for the same thing, the name here is the same.
"""

from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers import wikidata_claims as claims
from app.modules.enrichment.domain.record_identifiers import identifiers

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from app.modules.enrichment.adapters.providers.wikidata_claims import Entity

_MINUTE = "Q7727"
# The statements of each kind that name other records, by the field they fill.
_REFERENCES: dict[str, dict[str, str]] = {
    "movie": {
        "genres": "P136",
        "directors": "P57",
        "cast": "P161",
        "production_countries": "P495",
        "original_language": "P364",
    },
    "tv": {
        "genres": "P136",
        "creators": "P170",
        "cast": "P161",
        "networks": "P449",
        "origin_country": "P495",
        "original_language": "P364",
    },
    "book": {"authors": "P50", "genres": "P136", "original_language": "P407"},
    "person": {"birth_place": "P19", "occupations": "P106"},
}
# Fields that hold one name rather than a list of them.
_SINGLE = frozenset({"original_language", "birth_place"})
# Fields that name a place, which carry its point where the place's record has one.
_PLACES = frozenset({"birth_place"})
_CREDITS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "movie": (("directors", "Directed by", "P57"), ("cast", "Cast", "P161")),
    "tv": (("creators", "Created by", "P170"), ("cast", "Cast", "P161")),
    "book": (("authors", "Written by", "P50"),),
    "person": (),
}


def _listed(record: Entity, prop: str) -> list[str]:
    return claims.references(record, prop)[: claims.MAX_ENTRIES]


def referenced(kind: str, record: Entity) -> list[str]:
    """Every record `fields_of` needs the name of."""
    return [
        item
        for field, prop in _REFERENCES[kind].items()
        for item in _listed(record, prop)[: 1 if field in _SINGLE else None]
    ]


def places(kind: str, record: Entity) -> list[str]:
    """The records whose coordinates `fields_of` needs as well as their names."""
    return [
        item
        for field, prop in _REFERENCES[kind].items()
        if field in _PLACES
        for item in _listed(record, prop)[:1]
    ]


def _place(
    entity: Entity, full: Mapping[str, str], countries: Mapping[str, str]
) -> object:
    """A place's name, with its point where it has one."""
    name = full.get(str(entity.get("id"))) or str(claims.label(entity))
    point = claims.coordinates(entity)
    if point is None:
        return {"label": name}
    country = countries.get(str(entity.get("id")))
    return {
        "lat": point[0],
        "lon": point[1],
        "label": name,
        **({"country": country} if country else {}),
    }


def labelled(named: Mapping[str, Entity], ids: Iterable[str]) -> list[Entity]:
    """The records among `ids` that have a name, in order."""
    return [e for item in ids if (e := named.get(item)) and claims.label(e)]


def people_of(kind: str, record: Entity) -> list[tuple[str, str, list[str]]]:
    """The people behind a record, as `(group key, heading, their ids)`."""
    return [
        (key, heading, _listed(record, prop)) for key, heading, prop in _CREDITS[kind]
    ]


def fields_of(
    kind: str,
    record: Entity,
    named: Mapping[str, Entity],
    full_names: Mapping[str, str],
    countries: Mapping[str, str],
) -> dict[str, object]:
    """The record's fields, bar its own id and address.

    `full_names` names places with what they lie in, by their ids.
    """
    names: dict[str, object] = {}
    for field, prop in _REFERENCES[kind].items():
        entities = labelled(named, _listed(record, prop))
        if field in _PLACES:
            found_places = (_place(e, full_names, countries) for e in entities)
            names[field] = next(found_places, None)
            continue
        found = [str(claims.label(e)) for e in entities]
        names[field] = next(iter(found), None) if field in _SINGLE else found
    title = claims.label(record) or ""
    description = claims.text(record, "descriptions")
    if kind == "person":
        return {
            "name": title,
            "description": description,
            "also_known_as": claims.aliases(record),
            "birth_date": claims.date(record, "P569"),
            "death_date": claims.date(record, "P570"),
            "imdb_id": _first(record, "P345"),
            "tmdb_id": _first(record, "P4985"),
            "open_library_ids": claims.strings(record, "P648"),
            **names,
        }
    original = claims.monolingual(record, "P1476")
    if kind == "movie":
        released = claims.earliest(record, "P577")
        return {
            "title": title,
            "original_title": original,
            "description": description,
            "release_date": released,
            "release_year": _year(released),
            "runtime": claims.amount(record, "P2047", unit=_MINUTE),
            "imdb_id": _first(record, "P345"),
            "tmdb_id": _first(record, "P4947"),
            **names,
        }
    if kind == "tv":
        first = _first_shown(record)
        return {
            "name": title,
            "original_name": original,
            "description": description,
            "first_air_date": first,
            "first_air_year": _year(first),
            "last_air_date": claims.date(record, "P582"),
            "number_of_seasons": claims.amount(record, "P2437"),
            "number_of_episodes": claims.amount(record, "P1113"),
            "imdb_id": _first(record, "P345"),
            "tmdb_id": _first(record, "P4983"),
            **names,
        }
    published = claims.earliest(record, "P577")
    return {
        "title": title,
        "original_title": original,
        "description": description,
        "first_publish_date": published,
        "first_publish_year": _year(published),
        "open_library_work_id": _work_id(record),
        **names,
    }


# The Wikidata property each other database's id for a person is held in.
PERSON_AUTHORITIES: Final = {
    "viaf": "P214",
    "isni": "P213",
    "mbartist": "P434",
    "discogsartist": "P1953",
}


def shared_ids(kind: str, record: Entity) -> tuple[str, ...]:
    """The ids other sources know the record by, their own numbers for it included."""
    own = ("wikidata", record.get("id"))
    if kind == "book":
        return identifiers([own, ("olwork", _work_id(record))])
    tmdb = {"movie": "P4947", "tv": "P4983", "person": "P4985"}[kind]
    author = _open_library(record, "A") if kind == "person" else None
    # What a person is held as at the authority files and the music databases.
    people = (
        [(scheme, _first(record, prop)) for scheme, prop in PERSON_AUTHORITIES.items()]
        if kind == "person"
        else []
    )
    return identifiers(
        [
            own,
            ("imdb", _first(record, "P345")),
            (f"tmdb{kind}", _first(record, tmdb)),
            ("olauthor", author),
            *people,
        ]
    )


def year_line(kind: str, record: Entity) -> str | None:
    """The years that tell two records of one name apart, as a result's line."""
    if kind == "person":
        born = claims.date(record, "P569")
        died = claims.date(record, "P570")
        if not born:
            return None
        return f"born {born[:4]}, died {died[:4]}" if died else f"born {born[:4]}"
    if kind == "tv":
        words, date = "first shown", _first_shown(record)
    else:
        words = "released" if kind == "movie" else "first published"
        date = claims.earliest(record, "P577")
    return f"{words} {date[:4]}" if date else None


def _first(record: Entity, prop: str) -> str | None:
    return next(iter(claims.strings(record, prop)), None)


def _first_shown(record: Entity) -> str | None:
    return claims.earliest(record, "P580") or claims.earliest(record, "P577")


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date else None


def _work_id(record: Entity) -> str | None:
    """The Open Library work; its other ids there name authors or editions."""
    return _open_library(record, "W")


def _open_library(record: Entity, letter: str) -> str | None:
    """The first Open Library id of the sort `letter` ends (a work, an author)."""
    found = claims.strings(record, "P648")
    return next((i for i in found if i.endswith(letter)), None)
