"""Fields a review proposes adding to one item."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.new_fields import NewField, suggested_kinds
from app.modules.enrichment.domain.review import (
    FieldInfo,
    ItemSnapshot,
    build_changes,
    build_rows,
)
from app.modules.enrichment.domain.undo import build_undo
from app.shared_kernel.errors import ValidationError

ITEM = ItemSnapshot(
    name="Dune",
    description=None,
    tags=[],
    attributes={},
    version=datetime(2026, 12, 5, tzinfo=UTC),
    fields={
        "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
        "pages": FieldInfo(kind=TargetKind.NUMBER, label="Pages"),
    },
    reserved=frozenset({"signed"}),
)
WRITERS = NewField(key="written_by", label="Written by", kind=TargetKind.ORDERED_LIST)


def test_a_proposed_field_can_be_filled_like_any_other() -> None:
    """It is the item's own, and new."""
    item = ITEM.with_new_fields([WRITERS])

    assert item.fields["written_by"] == FieldInfo(
        kind=TargetKind.ORDERED_LIST, label="Written by", own=True, new=True
    )
    (row,) = build_rows({"authors": ["Herbert"]}, {"authors": "written_by"}, item, {})
    assert (row.target, row.converted, row.ticked) == ("written_by", ["Herbert"], True)


def test_a_source_field_of_the_same_name_goes_to_it_unasked() -> None:
    """So a second source with the same field joins it."""
    item = ITEM.with_new_fields([WRITERS])

    (row,) = build_rows({"written_by": ["Herbert"]}, {}, item, {})

    assert row.target == "written_by"


@pytest.mark.parametrize(
    ("key", "label", "kind"),
    [
        ("pages", "Other", TargetKind.TEXT),
        ("signed", "Other", TargetKind.TEXT),
        ("Bad Key", "Other", TargetKind.TEXT),
        ("__proto__", "Other", TargetKind.TEXT),
        ("constructor", "Other", TargetKind.TEXT),
        ("x" * 65, "Other", TargetKind.TEXT),
        ("other", "  ", TargetKind.TEXT),
        ("other", "x" * 101, TargetKind.TEXT),
        ("other", " pages", TargetKind.TEXT),
        ("other", "Other", TargetKind.TAGS),
    ],
)
def test_a_field_that_cannot_be_added_is_refused(
    key: str, label: str, kind: TargetKind
) -> None:
    """A key or name in use, a bad key, no name, or a kind that is not a detail."""
    with pytest.raises(ValidationError):
        ITEM.with_new_fields([NewField(key=key, label=label, kind=kind)])


def test_two_new_fields_cannot_share_a_key_or_a_name() -> None:
    """They are checked against each other too."""
    with pytest.raises(ValidationError):
        ITEM.with_new_fields([WRITERS, WRITERS])


def test_only_a_new_field_that_gets_a_value_is_added() -> None:
    """One left unticked is not."""
    item = ITEM.with_new_fields(
        [WRITERS, NewField(key="note", label="Note", kind=TargetKind.TEXT)]
    )

    changes = build_changes(item, {"written_by": ["Herbert"]})

    assert changes.new_fields == (WRITERS,)


def test_undoing_it_puts_the_items_own_fields_back_as_they_were() -> None:
    """Even when it had none."""
    item = ITEM.with_new_fields([WRITERS])
    changes = build_changes(item, {"written_by": ["Herbert"]})

    undo = build_undo(item, changes)

    assert undo.own_schema == {"type": "object", "properties": {}}
    assert undo.attributes == {}
    assert build_undo(item, build_changes(item, {"pages": 3})).own_schema is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["a"], ("list", "text", "longtext")),
        (412, ("number", "text")),
        (1964, ("number", "text", "partialdate")),
        ("412", ("number", "text", "longtext")),
        ("https://example.org/a", ("url", "text", "longtext")),
        ("1964-09-02", ("date", "partialdate", "text", "longtext")),
        ("1964-09", ("partialdate", "text", "longtext")),
        ("Frank", ("text", "longtext")),
        ("a\nb", ("longtext", "text")),
        ("x" * 151, ("longtext", "text")),
        ({"a": 1}, ()),
    ],
)
def test_the_kinds_a_value_could_be_kept_as_best_first(
    value: object, expected: tuple[str, ...]
) -> None:
    """The first is the one suggested."""
    assert tuple(kind.value for kind in suggested_kinds(value)) == expected


def test_the_fields_the_item_already_has_of_its_own_are_kept() -> None:
    """Adding one, and undoing that, leaves them."""
    own = {"type": "object", "properties": {"note": {"title": "Note"}}}
    item = replace(ITEM, own_schema=own).with_new_fields([WRITERS])
    changes = build_changes(item, {"written_by": ["Herbert"]})

    assert changes.own_schema == own
    assert build_undo(item, changes).own_schema == own


def test_a_place_can_be_kept_as_a_location_or_as_words() -> None:
    """A location first, then its name alone."""
    place = {"lat": 50.2, "lon": -5.0, "label": "Truro"}

    assert suggested_kinds(place) == (TargetKind.LOCATION, TargetKind.TEXT)
