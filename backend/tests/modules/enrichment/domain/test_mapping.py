"""Where a source's field goes by default."""

import pytest

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.mapping import propose_target

FIELDS = {
    "name": TargetKind.TEXT,
    "description": TargetKind.LONGTEXT,
    "tags": TargetKind.TAGS,
    "pages": TargetKind.NUMBER,
    "publish_year": TargetKind.PARTIAL_DATE,
    "written_by": TargetKind.TEXT,
}
LABELS = {"pages": "Pages", "written_by": "Authors"}


def test_the_core_fields_have_natural_targets() -> None:
    """A title goes to the name, and a description to the description."""
    assert propose_target("title", "Dune", FIELDS, LABELS) == "name"
    assert propose_target("description", "A desert planet.", FIELDS, LABELS) == (
        "description"
    )


@pytest.mark.parametrize("source_field", ["subjects", "tags", "genres"])
def test_nothing_is_ever_proposed_for_tags(source_field: str) -> None:
    """Tags are the person's own: a source fills them only when they choose that."""
    assert propose_target(source_field, ["Sci-fi"], FIELDS, LABELS) is None


def test_a_field_with_the_same_key_goes_there() -> None:
    """The source's `publish_year` meets the type's `publish_year`."""
    assert propose_target("publish_year", 1990, FIELDS, LABELS) == "publish_year"


def test_a_field_with_the_same_label_ignoring_case_and_punctuation_goes_there() -> None:
    """`page_count` is not `pages`, but `Authors` is the label of `written_by`."""
    assert propose_target("authors", ["Frank Herbert"], FIELDS, LABELS) == "written_by"
    assert propose_target("Pages", 412, FIELDS, LABELS) == "pages"


def test_nothing_is_proposed_when_nothing_matches() -> None:
    """The person chooses a target in the review."""
    assert propose_target("page_count", 412, FIELDS, LABELS) is None


def test_a_target_that_cannot_take_the_value_is_not_proposed() -> None:
    """A list of authors does not go into a number field, even by name."""
    assert propose_target("pages", ["a", "b"], FIELDS, LABELS) is None
    assert propose_target("title", None, FIELDS, LABELS) is None


def test_a_core_target_the_type_does_not_offer_is_not_proposed() -> None:
    """If a target is not among the fields, it is not proposed."""
    assert propose_target("title", "x", {"pages": TargetKind.NUMBER}, {}) is None


@pytest.mark.parametrize(
    ("source_field", "label"),
    [
        ("authors", "Author"),
        ("publisher", "Publishers"),
        ("countries", "Country"),
        ("country", "Countries"),
        ("addresses", "Address"),
    ],
)
def test_a_singular_name_meets_a_plural_one(source_field: str, label: str) -> None:
    """Either side may be the plural."""
    assert (
        propose_target(source_field, "x", {"f": TargetKind.TEXT}, {"f": label}) == "f"
    )


def test_a_name_the_source_gives_its_field_finds_one() -> None:
    """The source says what its field is usually called."""
    fields = {"born": TargetKind.PARTIAL_DATE}

    assert propose_target("birthday", "1964-09-02", fields, {}, ("born",)) == "born"
    assert propose_target("birthday", "1964-09-02", fields, {}) is None


def test_the_same_name_wins_over_a_looser_one() -> None:
    """A field spelt as the source spells it is preferred."""
    fields = {"author": TargetKind.TEXT, "authors": TargetKind.ORDERED_LIST}

    assert propose_target("authors", ["A"], fields, {}) == "authors"


def test_a_looser_name_never_proposes_tags() -> None:
    """Tags stay the person's own however the source's field is named."""
    assert propose_target("tag", ["a"], FIELDS, LABELS) is None
    assert propose_target("subjects", ["a"], FIELDS, LABELS, ("tags",)) is None
