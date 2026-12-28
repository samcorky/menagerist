"""One review across a type's sources: which agree, which differ, and what to write."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.combined_review import (
    CombinedReview,
    CombinedRow,
    Offer,
    Outcome,
    SourceField,
    SourceValues,
    combine,
    entry_key,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.review import Basis, FieldInfo, ItemSnapshot
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus

FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
    "born": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Born"),
    "height": FieldInfo(kind=TargetKind.NUMBER, label="Height"),
    "tracks": FieldInfo(kind=TargetKind.ORDERED_LIST, label="Tracks"),
}


def _item(name: str = "Zoë Example", **overrides: object) -> ItemSnapshot:
    values: dict[str, object] = {
        "name": name,
        "description": None,
        "tags": [],
        "attributes": {},
        "version": datetime(2026, 12, 5, tzinfo=UTC),
        "fields": FIELDS,
    }
    values.update(overrides)
    return ItemSnapshot(**values)  # type: ignore[arg-type]


def _source(
    provider: str, applied: dict[str, object] | None = None, **record: object
) -> SourceValues:
    return SourceValues(
        provider=provider,
        record=record,
        # Tags are only filled where someone chose that.
        mapping={"tags": "tags"},
        hashes={key: value_hash(value) for key, value in (applied or {}).items()},
    )


def _row(review: CombinedReview, target: str) -> CombinedRow:
    return next(r for r in review.rows if r.target == target)


def test_a_field_only_one_source_gives_is_taken_from_it() -> None:
    """Nothing to compare, and an empty field is filled."""
    review = combine([_source("wikidata", height=170), _source("tmdb")], _item())

    row = _row(review, "height")
    assert row.outcome is Outcome.ONLY
    assert row.proposed == 170
    assert row.chosen_from == ("wikidata",)
    assert (row.status, row.ticked) == (FieldStatus.NEW, True)
    assert [(o.provider, o.source_field, o.value) for o in row.offers] == [
        ("wikidata", "height", 170)
    ]


def test_text_agrees_whatever_its_case_accents_and_spacing() -> None:
    """The first source's spelling is the one written."""
    review = combine(
        [_source("wikidata", name="Zoë  Example"), _source("tmdb", name="zoe example")],
        _item(name=""),
    )

    row = _row(review, "name")
    assert row.outcome is Outcome.AGREE
    assert row.proposed == "Zoë  Example"
    assert row.chosen_from == ("wikidata", "tmdb")


def test_values_that_differ_offer_each_and_choose_the_first_source() -> None:
    """The source order decides, and the other value is there to pick."""
    review = combine(
        [_source("wikidata", height=170), _source("tmdb", height=172)], _item()
    )

    row = _row(review, "height")
    assert row.outcome is Outcome.DIFFER
    assert row.proposed == 170
    assert row.chosen_from == ("wikidata",)
    assert [o.value for o in row.offers] == [170, 172]
    assert row.ticked


def test_a_field_may_put_its_sources_in_its_own_order() -> None:
    """Sources the order leaves out follow in the type's order."""
    review = combine(
        [_source("wikidata", height=170), _source("tmdb", height=172)],
        _item(),
        order={"height": ["tmdb"]},
    )

    row = _row(review, "height")
    assert row.proposed == 172
    assert [o.provider for o in row.offers] == ["tmdb", "wikidata"]


@pytest.mark.parametrize(
    ("first", "second"),
    [("1964", "1964-09-02"), ("1964-09-02", "1964"), ("1964-09", "1964-09-02")],
)
def test_a_fuller_date_completes_one_that_agrees_with_it(
    first: str, second: str
) -> None:
    """More precise wins, whichever source it comes from."""
    review = combine(
        [_source("wikidata", born=first), _source("tmdb", born=second)], _item()
    )

    row = _row(review, "born")
    assert row.outcome is Outcome.AGREE
    assert row.proposed == "1964-09-02"


def test_a_date_that_disagrees_with_the_fuller_one_differs() -> None:
    """A third source cannot be folded into a month it contradicts."""
    review = combine(
        [
            _source("wikidata", born="1964"),
            _source("tmdb", born="1964-09"),
            _source("openlibrary", born="1964-10"),
        ],
        _item(),
    )

    row = _row(review, "born")
    assert row.outcome is Outcome.DIFFER
    assert row.proposed == "1964-09"
    assert row.chosen_from == ("tmdb",)


def test_a_date_the_item_already_holds_in_full_needs_nothing() -> None:
    """A source that knows only the year adds nothing."""
    review = combine(
        [_source("wikidata", born="1964")], _item(attributes={"born": "1964-09-02"})
    )

    row = _row(review, "born")
    assert (row.status, row.ticked) == (FieldStatus.SAME, False)


def test_a_typed_year_is_not_completed_without_asking() -> None:
    """The person's own value is only changed if they pick."""
    review = combine(
        [_source("wikidata", born="1964-09-02")], _item(attributes={"born": "1964"})
    )

    row = _row(review, "born")
    assert (row.status, row.ticked) == (FieldStatus.CONFLICT, False)


def test_a_year_a_source_gave_is_completed_by_a_later_source() -> None:
    """Nothing typed is lost, so the fuller date is taken."""
    review = combine(
        [
            _source("wikidata", applied={"born": "1964"}, born="1964"),
            _source("tmdb", born="1964-09-02"),
        ],
        _item(attributes={"born": "1964"}),
    )

    row = _row(review, "born")
    assert row.proposed == "1964-09-02"
    assert (row.status, row.ticked) == (FieldStatus.SOURCE_CHANGED, True)


def test_a_typed_value_is_listed_but_not_ticked() -> None:
    """A source that differs from what was typed waits to be picked."""
    review = combine(
        [_source("wikidata", height=170)], _item(attributes={"height": 180})
    )

    row = _row(review, "height")
    assert (row.current, row.status, row.ticked) == (180, FieldStatus.CONFLICT, False)


def test_a_value_the_person_picked_from_a_later_source_stays() -> None:
    """They chose it over the preferred source, and it still says the same."""
    review = combine(
        [
            _source("wikidata", height=170),
            _source("tmdb", applied={"height": 172}, height=172),
        ],
        _item(attributes={"height": 172}),
    )

    row = _row(review, "height")
    assert (row.status, row.ticked) == (FieldStatus.ITEM_EDITED, False)


def test_a_value_its_source_has_since_changed_is_updated() -> None:
    """The item still holds what that source gave before."""
    review = combine(
        [_source("wikidata", applied={"height": 170}, height=171)],
        _item(attributes={"height": 170}),
    )

    row = _row(review, "height")
    assert (row.status, row.ticked) == (FieldStatus.SOURCE_CHANGED, True)


def test_lists_merge_keeping_the_persons_entries_first() -> None:
    """One of each, ignoring case, accents and spaces, in the sources' order."""
    review = combine(
        [
            _source("wikidata", tags=["Zoe  EXAMPLE", "Z. E."]),
            _source("tmdb", tags=["z. e.", "Zed"]),
        ],
        _item(tags=["Zoë Example"]),
    )

    row = _row(review, "tags")
    assert (row.outcome, row.combined) == (Outcome.MERGED, True)
    assert row.proposed == ["Zoë Example", "Z. E.", "Zed"]
    assert row.chosen_from == ("wikidata", "tmdb")
    assert (row.status, row.ticked) == (FieldStatus.NEW, True)


def test_an_ordered_list_is_taken_whole_from_the_first_source() -> None:
    """Two track lists put together would be every track twice."""
    review = combine(
        [
            _source("wikidata", tracks=["A1. One", "A2. Two"]),
            _source("tmdb", tracks=["A1. One (3:00)", "A2. Two (4:00)"]),
        ],
        _item(),
    )

    row = _row(review, "tracks")
    assert (row.outcome, row.combined) == (Outcome.DIFFER, False)
    assert row.proposed == ["A1. One", "A2. Two"]
    assert row.chosen_from == ("wikidata",)
    assert [o.value for o in row.offers][1] == ["A1. One (3:00)", "A2. Two (4:00)"]
    assert (row.status, row.ticked) == (FieldStatus.NEW, True)


def test_a_list_with_nothing_to_add_needs_nothing() -> None:
    """Every entry is already there."""
    review = combine([_source("wikidata", tags=["Drama"])], _item(tags=["drama"]))

    row = _row(review, "tags")
    assert row.outcome is Outcome.ONLY
    assert row.proposed == ["drama"]
    assert row.chosen_from == ()
    assert (row.status, row.ticked) == (FieldStatus.SAME, False)


def test_an_entry_the_person_removed_stays_removed() -> None:
    """A source gave it once, and it is not there now."""
    review = combine(
        [_source("wikidata", tags=["Zed", "Zee"])],
        _item(),
        given={"tags": {entry_key("ZED")}},
    )

    assert _row(review, "tags").proposed == ["Zee"]


def test_rows_follow_the_items_fields_and_the_rest_is_listed_apart() -> None:
    """A source field that goes nowhere is shown with where it could go."""
    review = combine(
        [_source("wikidata", height=170, born="1964", nickname="Zed")], _item()
    )

    assert [r.target for r in review.rows] == ["born", "height"]
    assert review.unmapped == [
        SourceField(
            provider="wikidata",
            source_field="nickname",
            value="Zed",
            options=("name",),
            new_kinds=(TargetKind.TEXT, TargetKind.LONGTEXT),
        )
    ]


def test_the_source_fields_that_give_a_row_say_where_they_go() -> None:
    """So the person can see every field a source has, and send one elsewhere."""
    review = combine([_source("wikidata", height=170, nickname="Zed")], _item())

    assert [(f.source_field, f.target, f.basis) for f in review.placed] == [
        ("height", "height", Basis.SAME_NAME)
    ]
    assert [f.source_field for f in review.unmapped] == ["nickname"]


def test_a_source_offers_one_value_for_a_field() -> None:
    """Two of its fields proposed for one place: the first is the one offered."""
    review = combine([_source("wikidata", title="One", name="Two")], _item(name=""))

    row = _row(review, "name")
    assert [(o.source_field, o.value) for o in row.offers] == [("title", "One")]
    # The other is listed as not placed, so it can still be sent elsewhere.
    assert [(f.source_field, f.target) for f in review.unmapped] == [("name", None)]


def test_a_place_still_to_be_looked_up_waits_with_its_field() -> None:
    """It is listed apart, so no empty value is offered for the field."""
    fields = {"birthplace": FieldInfo(kind=TargetKind.LOCATION, label="Birthplace")}
    review = combine(
        [_source("tmdb", birthplace={"label": "Chicago"})], _item(fields=fields)
    )

    assert review.rows == []
    (found,) = review.unmapped
    assert (found.target, found.options) == ("birthplace", ("birthplace",))


def test_the_default_pick_is_the_first_source_chosen_from_or_offering() -> None:
    """A list that combines names none; a row nothing chose takes its first offer."""
    chosen = CombinedRow(
        target="year",
        target_kind=TargetKind.TEXT,
        current=None,
        outcome=Outcome.DIFFER,
        offers=(
            Offer(provider="wiki", source_field="y", value="1"),
            Offer(provider="films", source_field="y", value="2"),
        ),
        proposed="2",
        chosen_from=("films",),
        status=FieldStatus.NEW,
        ticked=True,
    )

    assert chosen.default_pick == "films"
    assert replace(chosen, chosen_from=()).default_pick == "wiki"
    assert replace(chosen, combined=True).default_pick is None
