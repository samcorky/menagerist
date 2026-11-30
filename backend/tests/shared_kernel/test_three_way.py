"""Telling what the item changed from what the source changed."""

import pytest

from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus, compare

LAST = value_hash("Dune")


@pytest.mark.parametrize("empty", [None, "", [], {}])
def test_an_item_with_nothing_there_takes_the_new_value(empty: object) -> None:
    """Nothing to lose, so it is offered as new, whatever happened before."""
    assert compare(empty, None, "Dune") is FieldStatus.NEW
    assert compare(empty, LAST, "Dune: Messiah") is FieldStatus.NEW


def test_the_same_value_needs_no_change_even_if_the_item_was_edited_to_it() -> None:
    """Edited by hand to what the source says is not a conflict."""
    assert compare("Dune", None, "Dune") is FieldStatus.SAME
    assert compare("Dune", value_hash("Arrakis"), "Dune") is FieldStatus.SAME


def test_only_the_source_changed_when_the_item_still_has_what_was_applied() -> None:
    """The item is untouched since last time, so the new value is safe."""
    assert compare("Dune", LAST, "Dune (1965)") is FieldStatus.SOURCE_CHANGED


def test_only_the_item_changed_when_the_source_still_says_what_it_did() -> None:
    """The person's edit is theirs; the source has nothing new to say."""
    assert compare("My Dune", LAST, "Dune") is FieldStatus.ITEM_EDITED


def test_both_changed_is_a_conflict() -> None:
    """Neither side matches what was applied."""
    assert compare("My Dune", LAST, "Dune (1965)") is FieldStatus.CONFLICT


def test_a_value_with_nothing_applied_before_that_differs_is_a_conflict() -> None:
    """With no baseline, the item's own value is not overwritten by default."""
    assert compare("My Dune", None, "Dune") is FieldStatus.CONFLICT


@pytest.mark.parametrize("held", [0, 400, False, 4.5])
def test_a_number_or_flag_is_a_value_even_when_it_is_zero_or_false(
    held: object,
) -> None:
    """Only nothing, blank text and empty collections count as empty."""
    assert compare(held, None, 412) is FieldStatus.CONFLICT
    assert compare(held, value_hash(held), 412) is FieldStatus.SOURCE_CHANGED
