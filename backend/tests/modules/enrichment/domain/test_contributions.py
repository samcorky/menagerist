"""What each source gave, once a person's choices from a combined review are known."""

from app.modules.enrichment.domain.combined_review import (
    CombinedRow,
    Offer,
    Outcome,
    entry_key,
)
from app.modules.enrichment.domain.contributions import contributions
from app.modules.enrichment.domain.conversion import TargetKind
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus


def _row(target: str, current: object = None, **offers: object) -> CombinedRow:
    return CombinedRow(
        target=target,
        target_kind=TargetKind.ORDERED_LIST if target == "aka" else TargetKind.NUMBER,
        current=current,
        outcome=Outcome.AGREE,
        offers=tuple(
            Offer(provider=provider, source_field=f"{provider}_{target}", value=value)
            for provider, value in offers.items()
        ),
        proposed=None,
        chosen_from=(),
        status=FieldStatus.NEW,
        ticked=True,
    )


def test_the_sources_whose_value_was_written_gave_it() -> None:
    """The others are left with no digest for it."""
    rows = [_row("length", wiki=136, films=150, other=136)]

    gave = contributions(rows, {"length": 136})

    assert set(gave) == {"wiki", "other"}
    assert gave["wiki"].hashes == {"wiki_length": value_hash(136)}
    assert gave["wiki"].mapping == {"wiki_length": "length"}
    assert gave["wiki"].given == {}


def test_every_source_of_a_list_gave_the_entries_that_are_now_there() -> None:
    """Its digest is of its own list, so a review of it alone reads it rightly."""
    rows = [_row("aka", wiki=["One", "Two"], films=["Three"])]

    gave = contributions(rows, {"aka": ["one", "Two"]})

    assert set(gave) == {"wiki"}
    assert gave["wiki"].hashes == {"wiki_aka": value_hash(["One", "Two"])}
    assert gave["wiki"].given == {"aka": [entry_key("one"), entry_key("two")]}


def test_a_list_left_alone_still_records_what_the_item_already_has() -> None:
    """Removing one of those entries later keeps it removed."""
    gave = contributions([_row("aka", ["One"], wiki=["One", "Two"])], {})

    assert gave["wiki"].given == {"aka": [entry_key("one")]}
    assert (gave["wiki"].hashes, gave["wiki"].mapping) == ({}, {})


def test_a_field_left_alone_is_given_by_the_sources_that_agree_with_it() -> None:
    """A source found later shows the values it matches, with nothing written."""
    gave = contributions([_row("length", 136, wiki=136, films=150)], {})

    assert set(gave) == {"wiki"}
    assert gave["wiki"].hashes == {"wiki_length": value_hash(136)}
    assert gave["wiki"].mapping == {"wiki_length": "length"}


def test_a_field_left_alone_that_is_empty_or_differs_gives_nothing() -> None:
    """Nothing was taken from anyone, and nothing is agreed with."""
    assert contributions([_row("length", None, wiki=136)], {}) == {}
    assert contributions([_row("length", 150, wiki=136)], {}) == {}
