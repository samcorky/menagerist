"""The shared ids a person keeps in an item's own fields."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.item_identifiers import identifiers_in
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot


def item(**fields: tuple[str, Any]) -> ItemSnapshot:
    """An item whose fields are given as `key=(label, value)`."""
    return ItemSnapshot(
        name="Dune",
        description=None,
        tags=[],
        attributes={key: value for key, (_, value) in fields.items()},
        version=datetime(2026, 12, 4, tzinfo=UTC),
        fields={
            key: FieldInfo(kind=TargetKind.TEXT, label=label)
            for key, (label, _) in fields.items()
        },
    )


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"isbn": ("ISBN", "978-0-441-17271-9")}, ("isbn:9780441172719",)),
        ({"code": ("ISBN-10", "0-441-17271-7")}, ("isbn:9780441172719",)),
        ({"imdb_id": ("Id", "tt0087182")}, ("imdb:tt0087182",)),
        (
            {"page": ("Link", "https://www.imdb.com/name/nm0000174/?ref_=x")},
            ("imdb:nm0000174",),
        ),
        ({"x": ("IMDb", "tt0092099")}, ("imdb:tt0092099",)),
        ({"wikidata": ("Wikidata", "q190192")}, ("wikidata:Q190192",)),
        (
            {"site": ("Web", "https://www.wikidata.org/wiki/Q190192")},
            ("wikidata:Q190192",),
        ),
        (
            {"isbns": ("ISBNs", ["9780441172719", "not one", 5])},
            ("isbn:9780441172719",),
        ),
        ({"part_number": ("Part number", "lm317t")}, ("mpn:LM317T",)),
        ({"code": ("MPN", "RC0603FR-0710KL")}, ("mpn:RC0603FR-0710KL",)),
    ],
)
def test_an_id_in_a_field_that_names_it_or_a_link_to_it_counts(
    fields: dict[str, tuple[str, Any]], expected: tuple[str, ...]
) -> None:
    """Checked and put in its one form."""
    assert identifiers_in(item(**fields)) == expected


@pytest.mark.parametrize(
    "fields",
    [
        {"serial": ("Serial number", "9780441172719")},
        {"notes": ("Notes", "tt0087182")},
        {"isbn": ("ISBN", "9780441172718")},
        {"isbn": ("ISBN", None)},
        {"link": ("Link", "https://example.com/title/tt0087182")},
    ],
)
def test_nothing_else_is_read_as_an_id(fields: dict[str, tuple[str, Any]]) -> None:
    """A number elsewhere, a bad checksum or another site is not trusted."""
    assert identifiers_in(item(**fields)) == ()


def test_a_value_with_no_field_of_its_own_is_left_alone() -> None:
    """Only the type's fields are read."""
    snapshot = item()
    snapshot.attributes["isbn"] = "9780441172719"

    assert identifiers_in(snapshot) == ()
