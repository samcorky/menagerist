"""A record written as JSON reads back the same; an older entry is asked for again."""

from datetime import UTC, datetime

from app.modules.enrichment.adapters.record_json import dump_record, load_record
from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
    Localisation,
    RegionalRelease,
)

READ = datetime(2026, 12, 26, 9, 30, tzinfo=UTC)


def test_a_record_reads_back_as_it_was_written() -> None:
    """Every part survives, the time it was read included."""
    record = EnrichedRecord(
        read_at=READ,
        external_id="603",
        kind="movie",
        fields={"title": "The Matrix", "runtime": 136, "genres": ["Action"]},
        identifiers=("imdb:tt0133093",),
        image="/poster.jpg",
        releases=(RegionalRelease(region="GB", date="1999-06-11", platform=None),),
        localisations=(Localisation(region="DE", title="Matrix", image=None),),
    )

    assert load_record(dump_record(record)) == record


def test_an_entry_from_before_pictures_or_read_times_is_read_again() -> None:
    """What it does not say is unknown, not absent, so it is not an answer."""
    old = {"external_id": "x", "kind": "book", "fields": {}, "identifiers": []}
    dated = {**old, "read_at": READ.isoformat()}

    assert load_record(old) is None
    assert load_record({**old, "image": None}) is None
    assert load_record({**dated, "image": None}) is not None
    assert load_record({**dated, "image": "OL1A"}) is not None


def test_what_is_not_a_record_reads_as_none() -> None:
    """A wrong shape, a bad time or no entry at all is not taken as a record."""
    base: dict[str, object] = {
        "external_id": "x",
        "kind": "book",
        "fields": {},
        "image": None,
    }

    assert load_record(None) is None
    assert load_record(["x"]) is None
    assert load_record({**base, "fields": []}) is None
    assert load_record({**base, "read_at": "not a time"}) is None
    assert load_record({**base, "read_at": 5}) is None


def test_odd_lists_inside_a_record_are_dropped_not_failed() -> None:
    """A list that is not texts, or rows of the wrong length, are left out."""
    entry: dict[str, object] = {
        "read_at": READ.isoformat(),
        "external_id": "x",
        "kind": "book",
        "fields": {},
        "image": 7,
        "identifiers": ["isbn:1", 2],
        "releases": [["GB", "2020", None], ["US"], "x", [None, "2021", None]],
        "localisations": [["FR", "Titre", None], [None, "No region", None]],
    }

    record = load_record(entry)

    assert record is not None
    assert record.image is None
    assert record.identifiers == ("isbn:1",)
    assert record.releases == (
        RegionalRelease(region="GB", date="2020", platform=None),
    )
    assert record.localisations == (
        Localisation(region="FR", title="Titre", image=None),
    )
    lone = load_record({**entry, "identifiers": "isbn:1"})
    assert lone is not None
    assert lone.identifiers == ()
