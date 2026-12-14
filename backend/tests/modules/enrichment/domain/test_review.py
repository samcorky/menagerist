"""The rows of a review: each source field against what the item holds."""

from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.combined_review import SourceValues, combine
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.review import (
    Basis,
    FieldInfo,
    ItemChanges,
    ItemSnapshot,
    ReviewRow,
    build_changes,
    build_rows,
)
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus

FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "description": FieldInfo(kind=TargetKind.LONGTEXT, label="Description"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
    "pages": FieldInfo(kind=TargetKind.NUMBER, label="Pages"),
    "published": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Published"),
    "written_by": FieldInfo(kind=TargetKind.TEXT, label="Authors"),
}


def _item(**overrides: object) -> ItemSnapshot:
    values: dict[str, object] = {
        "name": "Dune",
        "description": None,
        "tags": [],
        "attributes": {},
        "version": datetime(2026, 11, 30, tzinfo=UTC),
        "fields": FIELDS,
    }
    values.update(overrides)
    return ItemSnapshot(**values)  # type: ignore[arg-type]


def _row(rows: list[ReviewRow], source_field: str) -> ReviewRow:
    return next(r for r in rows if r.source_field == source_field)


def test_the_core_fields_are_matched_by_their_usual_names() -> None:
    """A title and a description are placed; subjects wait to be given a place."""
    rows = build_rows(
        {"title": "Dune", "description": "A desert planet.", "subjects": ["Sci-fi"]},
        {},
        _item(),
        {},
    )

    assert _row(rows, "title").target == "name"
    assert _row(rows, "description").target == "description"
    assert _row(rows, "subjects").target is None


def test_a_field_the_item_has_nothing_for_is_new_and_ticked() -> None:
    """Nothing to lose, so it is accepted by default."""
    row = _row(
        build_rows({"description": "A desert planet."}, {}, _item(), {}), "description"
    )

    assert (row.status, row.ticked) == (FieldStatus.NEW, True)
    assert (row.current, row.converted) == (None, "A desert planet.")


def test_a_field_the_item_already_has_is_not_ticked() -> None:
    """The same value needs no change, so there is nothing to accept."""
    row = _row(build_rows({"title": "Dune"}, {}, _item(), {}), "title")

    assert (row.status, row.ticked) == (FieldStatus.SAME, False)


def test_the_source_changing_a_field_the_item_still_has_as_applied_is_ticked() -> None:
    """The item is untouched since last time, so the newer value is safe."""
    hashes = {"title": value_hash("Dune")}

    row = _row(build_rows({"title": "Dune (1965)"}, {}, _item(), hashes), "title")

    assert (row.status, row.ticked) == (FieldStatus.SOURCE_CHANGED, True)


def test_a_field_the_person_edited_is_not_ticked() -> None:
    """The person's edit is theirs, whether or not the source also moved."""
    hashes = {"title": value_hash("Dune")}
    item = _item(name="My Dune")

    edited = _row(build_rows({"title": "Dune"}, {}, item, hashes), "title")
    conflict = _row(build_rows({"title": "Dune (1965)"}, {}, item, hashes), "title")

    assert (edited.status, edited.ticked) == (FieldStatus.ITEM_EDITED, False)
    assert (conflict.status, conflict.ticked) == (FieldStatus.CONFLICT, False)


def test_tags_are_added_to_not_replaced() -> None:
    """New subjects are safe to add; ones the item already has need nothing."""
    item = _item(tags=["dune", "classic"])

    chosen = {"subjects": "tags"}

    adds = _row(
        build_rows({"subjects": ["dune", "Sci-fi"]}, chosen, item, {}), "subjects"
    )
    nothing = _row(build_rows({"subjects": ["dune"]}, chosen, item, {}), "subjects")

    assert (adds.status, adds.ticked) == (FieldStatus.NEW, True)
    assert (nothing.status, nothing.ticked) == (FieldStatus.SAME, False)


def test_a_stored_mapping_beats_the_proposal() -> None:
    """What was chosen for the type is where the field goes."""
    row = _row(
        build_rows({"page_count": 412}, {"page_count": "pages"}, _item(), {}),
        "page_count",
    )

    assert row.target == "pages"
    assert row.converted == 412


def test_a_mapping_to_a_field_the_type_no_longer_has_shows_as_unmapped() -> None:
    """A deleted or archived field is not an error."""
    row = _row(
        build_rows({"page_count": 412}, {"page_count": "gone"}, _item(), {}),
        "page_count",
    )

    assert (row.target, row.status, row.ticked) == (None, None, False)


def test_a_value_the_target_cannot_take_has_no_target() -> None:
    """A list of authors does not go into the number field it was mapped to."""
    row = _row(
        build_rows({"authors": ["a", "b"]}, {"authors": "pages"}, _item(), {}),
        "authors",
    )

    assert (row.target, row.converted, row.status) == (None, None, None)


def test_a_row_lists_the_fields_that_could_take_its_value() -> None:
    """The person chooses from what fits, in the order the type lists its fields."""
    rows = build_rows(
        {"publish_year": 1990, "isbn": ["9780140328721"]}, {}, _item(), {}
    )

    assert _row(rows, "publish_year").options == (
        "name",
        "description",
        "pages",
        "published",
        "written_by",
    )
    assert _row(rows, "isbn").options == ("name", "description", "tags", "written_by")


def test_rows_follow_the_order_of_the_source() -> None:
    """The source's own field order is kept."""
    rows = build_rows({"b": "1", "a": "2"}, {}, _item(), {})

    assert [r.source_field for r in rows] == ["b", "a"]


def test_a_field_stored_in_the_items_details_is_read_from_there() -> None:
    """A custom field's current value comes from the item's attributes."""
    item = _item(attributes={"pages": 400})

    row = _row(
        build_rows({"page_count": 412}, {"page_count": "pages"}, item, {}), "page_count"
    )

    assert (row.current, row.status) == (400, FieldStatus.CONFLICT)


def test_changes_set_the_core_fields_and_merge_the_details() -> None:
    """A name and a description replace; a custom field joins the item's details."""
    item = _item(attributes={"pages": 400, "rating": 5})

    changes = build_changes(
        item, {"name": "Dune (1965)", "description": "Sand.", "pages": 412}
    )

    assert changes == ItemChanges(
        name="Dune (1965)",
        description="Sand.",
        tags=None,
        attributes={"pages": 412, "rating": 5},
    )


def test_changes_add_tags_without_repeating_or_dropping_any() -> None:
    """New tags follow the item's own, in order, with none twice."""
    item = _item(tags=["dune", "classic"])

    changes = build_changes(item, {"tags": ["classic", "sci-fi", "sci-fi", "epic"]})

    assert changes.tags == ["dune", "classic", "sci-fi", "epic"]


def test_changes_leave_out_what_was_not_accepted() -> None:
    """Only the accepted targets are touched."""
    changes = build_changes(_item(), {"name": "Dune (1965)"})

    assert changes == ItemChanges(
        name="Dune (1965)", description=None, tags=None, attributes=None
    )


def test_a_looser_match_never_takes_a_target_another_field_has() -> None:
    """Of two fields that could mean "Year", the one named for it has it."""
    item = ItemSnapshot(
        name="Dune",
        description=None,
        tags=[],
        attributes={},
        fields={"year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year")},
        version=datetime(2026, 11, 30, tzinfo=UTC),
    )
    names = {"published": ("year",), "released": ("year",)}

    rows = build_rows(
        {"published": "1964", "year": "1965", "released": "1966"}, {}, item, {}, names
    )
    loose = build_rows({"published": "1964", "released": "1966"}, {}, item, {}, names)

    assert [r.target for r in rows] == [None, "year", None]
    assert [r.target for r in loose] == ["year", None]


def test_the_combined_review_uses_each_sources_names() -> None:
    """A source's own name for a field places it in the review of all sources too."""
    item = _item()
    source = SourceValues(
        provider="people",
        record={"birthday": "1964-09-02"},
        mapping={},
        names={"birthday": ("published",)},
    )

    review = combine([source], item)

    assert [row.target for row in review.rows] == ["published"]


GENRES = ("Sci-fi", "Drama", "Comédie")


def _choosing() -> ItemSnapshot:
    return _item(
        fields={
            "genres": FieldInfo(
                kind=TargetKind.MULTI_CHOICE, label="Genres", options=GENRES
            ),
            "language": FieldInfo(
                kind=TargetKind.CHOICE, label="Language", options=("English", "French")
            ),
        }
    )


def test_choice_fields_take_only_what_they_offer() -> None:
    """Matched ignoring case and accents, and written as the field has them."""
    rows = build_rows(
        {"genres": ["SCI-FI", "comedie", "Western", "sci-fi"], "language": "english"},
        {},
        _choosing(),
        {},
    )

    assert [(r.target, r.converted) for r in rows] == [
        ("genres", ["Sci-fi", "Comédie"]),
        ("language", "English"),
    ]


def test_a_value_naming_no_choice_or_two_for_one_goes_nowhere() -> None:
    """Nothing is made up for a field that cannot take it."""
    rows = build_rows(
        {"genres": ["Western"], "language": ["English", "French"]}, {}, _choosing(), {}
    )

    assert [(r.target, r.options) for r in rows] == [
        (None, ()),
        (None, ()),
    ]


def test_the_choices_of_several_sources_merge() -> None:
    """A field of several choices gains each source's."""
    review = combine(
        [
            SourceValues(provider="a", record={"genres": ["drama"]}, mapping={}),
            SourceValues(provider="b", record={"genres": ["Sci-Fi"]}, mapping={}),
        ],
        _choosing(),
    )

    [row] = review.rows
    assert row.proposed == ["Drama", "Sci-fi"]


@pytest.mark.parametrize("kind", [TargetKind.CHOICE, TargetKind.MULTI_CHOICE])
def test_a_new_field_cannot_be_a_choice(kind: TargetKind) -> None:
    """A new field has no choices to offer."""
    with pytest.raises(ValidationError):
        _item().with_new_fields([NewField(key="k", label="K", kind=kind)])


def test_a_row_says_why_it_goes_where_it_does() -> None:
    """A saved choice, the same name and a similar name are told apart."""
    rows = build_rows(
        {"page_count": 412, "authors": "Herbert", "unknown": "x"},
        {"page_count": "pages"},
        _item(),
        {},
    )

    assert _row(rows, "page_count").basis is Basis.CHOSEN
    assert _row(rows, "authors").basis is Basis.SAME_NAME
    assert _row(rows, "unknown").basis is None


def test_a_similar_name_is_called_one() -> None:
    """A singular is not the plural field's own name, so it is a similar one."""
    row = _row(build_rows({"author": "Frank"}, {}, _item(), {}), "author")

    assert (row.target, row.basis) == ("written_by", Basis.SIMILAR_NAME)


@pytest.mark.parametrize(
    ("source_field", "basis"),
    [("birthplace", Basis.SAME_NAME), ("birth_place", Basis.SAME_NAME)],
)
def test_a_place_known_by_name_goes_to_the_location_field(
    source_field: str, basis: Basis
) -> None:
    """It has a field before it is looked up, and nothing is written to it yet."""
    item = _item(
        fields={
            "birthplace": FieldInfo(kind=TargetKind.LOCATION, label="Birthplace"),
        }
    )

    (row,) = build_rows({source_field: {"label": "Chicago"}}, {}, item, {})

    assert (row.target, row.basis) == ("birthplace", basis)
    assert (row.converted, row.status, row.ticked) == (None, None, False)
    assert row.options == ("birthplace",)
