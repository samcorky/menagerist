"""Offering a source's value as a new choice, and adding one."""

from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.new_choices import (
    ChoiceOffer,
    NewChoice,
    choice_offers,
)
from app.modules.enrichment.domain.review import (
    FieldInfo,
    ItemSnapshot,
    build_changes,
    build_rows,
)
from app.shared_kernel.errors import ValidationError


def _item(*, own: bool = False) -> ItemSnapshot:
    return ItemSnapshot(
        name="Dune",
        description=None,
        tags=[],
        attributes={},
        version=datetime(2026, 12, 5, tzinfo=UTC),
        fields={
            "genres": FieldInfo(
                kind=TargetKind.MULTI_CHOICE,
                label="Genre",
                options=("Drama",),
                addable=True,
                own=own,
            ),
            "format": FieldInfo(
                kind=TargetKind.CHOICE,
                label="Format",
                options=("Hardback",),
                addable=True,
            ),
            "listed": FieldInfo(kind=TargetKind.CHOICE, label="Listed", options=("A",)),
            "pages": FieldInfo(kind=TargetKind.NUMBER, label="Pages"),
        },
    )


def test_values_a_field_does_not_offer_are_listed_once_each() -> None:
    """The field is found by name, whether or not any value fits it."""
    record = {
        "genres": ["drama", "Western", " western ", "", 3, "x" * 101],
        "binding": "Paperback",
        "listed": "B",
        "pages": 412,
        "other": "y",
    }

    offers = choice_offers(record, {"binding": "format"}, _item().fields)

    assert offers == [
        ChoiceOffer(target="genres", source_field="genres", value="Western"),
        ChoiceOffer(target="format", source_field="binding", value="Paperback"),
    ]


def test_the_sources_own_names_find_the_field_too() -> None:
    """As they do when a value is placed."""
    offers = choice_offers(
        {"binding": ["Paperback"]}, {}, _item().fields, {"binding": ("format",)}
    )

    assert [o.target for o in offers] == ["format"]


def test_a_field_for_one_choice_is_offered_nothing_from_several() -> None:
    """It could not hold them."""
    assert choice_offers({"format": ["A", "B"]}, {}, _item().fields) == []


def test_an_added_choice_is_taken_and_written_with_the_value() -> None:
    """The review reads as if the field offered it."""
    item = _item().with_new_choices([NewChoice(target="genres", value=" Western ")])

    [row] = build_rows({"genres": ["western"]}, {}, item, {})
    changes = build_changes(item, {"genres": row.converted})

    assert row.converted == ["Western"]
    assert changes.new_choices == (NewChoice(target="genres", value="Western"),)
    assert choice_offers({"genres": ["western"]}, {}, item.fields) == []


def test_a_choice_nothing_uses_is_not_added() -> None:
    """Only a value being written adds its choice."""
    item = _item().with_new_choices([NewChoice(target="format", value="Paperback")])

    assert build_changes(item, {"format": "Hardback"}).new_choices == ()
    assert build_changes(item, {"format": "Paperback"}).new_choices != ()


@pytest.mark.parametrize(
    ("target", "value"),
    [
        ("listed", "B"),
        ("pages", "B"),
        ("gone", "B"),
        ("genres", " "),
        ("genres", "x" * 101),
        ("genres", "DRAMA"),
    ],
)
def test_a_choice_that_cannot_be_added_is_refused(target: str, value: str) -> None:
    """A saved list, another kind, a blank, long or known value."""
    with pytest.raises(ValidationError):
        _item().with_new_choices([NewChoice(target=target, value=value)])


def test_without_permission_only_own_fields_gain_choices() -> None:
    """The type is left alone."""
    item = _item(own=True).without_additions_to_types()

    assert [key for key, info in item.fields.items() if info.addable] == ["genres"]
