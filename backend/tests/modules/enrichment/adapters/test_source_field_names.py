"""The other names the sources' shared fields are known by, put to work in a review."""

from datetime import UTC, datetime

from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.domain.combined_review import Outcome, SourceValues, combine
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot

PERSON = ItemSnapshot(
    name="Arnold Schwarzenegger",
    description=None,
    tags=[],
    attributes={},
    version=datetime(2026, 12, 6, tzinfo=UTC),
    fields={
        "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
        "birthday": FieldInfo(kind=TargetKind.DATE, label="Birthday"),
        "deathday": FieldInfo(kind=TargetKind.DATE, label="Deathday"),
    },
)


def _source(provider: str, **record: object) -> SourceValues:
    return SourceValues(provider=provider, record=record, mapping={}, names=FIELD_NAMES)


def test_the_same_birth_date_from_three_sources_is_one_field_that_agrees() -> None:
    """Each source names it its own way and writes it its own way."""
    review = combine(
        [
            _source("tmdb", birthday="1947-07-30", deathday=None),
            _source("wikidata", birth_date="1947-07-30", death_date=None),
            _source("open_library", birth_date="30 Jul 1947", death_date=None),
        ],
        PERSON,
    )

    row = next(r for r in review.rows if r.target == "birthday")
    assert row.outcome is Outcome.AGREE
    assert row.proposed == "1947-07-30"
    assert [(o.provider, o.source_field) for o in row.offers] == [
        ("tmdb", "birthday"),
        ("wikidata", "birth_date"),
        ("open_library", "birth_date"),
    ]
    assert not any(u.source_field == "birth_date" for u in review.unmapped)


def test_a_death_date_is_found_under_the_other_name_too() -> None:
    """The same goes for the day of death."""
    review = combine(
        [
            _source("tmdb", deathday="2001-05-04"),
            _source("wikidata", death_date="2001-05-04"),
        ],
        PERSON,
    )

    row = next(r for r in review.rows if r.target == "deathday")
    assert row.outcome is Outcome.AGREE
