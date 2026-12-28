"""What a fill run says it would write: each field by its title, with its value."""

import pytest

from app.modules.enrichment.application.fill_plan import default_fill
from app.modules.enrichment.domain.combined_review import CombinedRow, Offer, Outcome
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_run import FillField
from app.shared_kernel.three_way import FieldStatus

pytestmark = pytest.mark.fast


def _row(
    target: str,
    *offers: Offer,
    proposed: object = None,
    chosen_from: tuple[str, ...] = (),
    ticked: bool = True,
    combined: bool = False,
    current: object = None,
) -> CombinedRow:
    return CombinedRow(
        target=target,
        target_kind=TargetKind.TEXT,
        current=current,
        outcome=Outcome.DIFFER,
        offers=offers,
        proposed=proposed,
        chosen_from=chosen_from,
        status=FieldStatus.NEW,
        ticked=ticked,
        combined=combined,
    )


def _offer(provider: str, value: object) -> Offer:
    return Offer(provider=provider, source_field="x", value=value)


def test_a_field_is_named_by_its_title_with_its_default_sources_value() -> None:
    """The value of the source a review takes unless told otherwise."""
    row = _row(
        "birthplace",
        _offer("wikidata", "Leeds"),
        _offer("tmdb", "Leeds, England"),
        proposed="Leeds, England",
        chosen_from=("tmdb",),
    )

    assert default_fill([row], {"birthplace": "Born in"}) == (
        FillField(key="birthplace", title="Born in", value="Leeds, England"),
    )


def test_a_field_the_type_does_not_name_is_titled_from_its_key() -> None:
    """Such as the item's own description."""
    row = _row("short_description", _offer("wikidata", "An actor."))

    assert default_fill([row], {}) == (
        FillField(
            key="short_description", title="Short description", value="An actor."
        ),
    )


def test_a_combined_list_says_what_it_would_become() -> None:
    """It takes every source's entries, so no one source's value."""
    row = _row(
        "tags",
        _offer("a", ["drama"]),
        _offer("b", ["comedy"]),
        proposed=["drama", "comedy"],
        combined=True,
    )

    assert default_fill([row], {"tags": "Tags"})[0].value == ["drama", "comedy"]


def test_a_combined_list_shows_only_what_it_adds_to_the_item() -> None:
    """The item's own entries stay; listing them first would hide what is new."""
    row = _row(
        "tags",
        _offer("a", ["drama"]),
        proposed=["a", "b", "c", "d", "e", "drama"],
        combined=True,
        current=["a", "b", "c", "d", "e"],
    )

    assert default_fill([row], {"tags": "Tags"})[0].value == ["drama"]


def test_a_field_the_review_leaves_unticked_is_left_out() -> None:
    """As the run writes only what the review would."""
    row = _row("year", _offer("a", "1999"), ticked=False)

    assert default_fill([row], {"year": "Year"}) == ()


def test_a_long_value_is_kept_only_as_far_as_the_page_shows_it() -> None:
    """A run keeps it for the page; filling in reviews the item again."""
    text = _row("biography", _offer("a", "x" * 500))
    names = _row("aliases", _offer("a", [f"n{i}" for i in range(9)]))
    height = _row("height", _offer("a", 1.93))

    fill = default_fill([text, names, height], {})

    assert fill[0].value == "x" * 120
    assert fill[1].value == ["n0", "n1", "n2", "n3", "n4"]
    assert fill[2].value == 1.93
