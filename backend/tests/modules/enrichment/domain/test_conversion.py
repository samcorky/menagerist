"""The kinds of field enrichment writes to, and converting for them."""

import pytest

from app.modules.enrichment.domain.conversion import OFFERING_KINDS, TargetKind, convert
from app.shared_kernel.value_conversion import clock_seconds, value_converters


def test_every_target_kind_has_a_converter_in_the_shared_registry() -> None:
    """A kind enrichment offers is never one nothing can convert to."""
    plain = set(TargetKind) - OFFERING_KINDS
    assert {kind.value for kind in plain} <= value_converters.kinds()


def test_converting_uses_the_shared_converters() -> None:
    """The review's "New" value is what the shared converter gives."""
    assert convert(["Frank Herbert", "Brian Herbert"], TargetKind.TEXT) == (
        "Frank Herbert, Brian Herbert"
    )
    assert convert(1990, TargetKind.PARTIAL_DATE) == "1990"
    assert convert("1964-09-02", TargetKind.PARTIAL_DATE) == "1964-09-02"
    assert convert("1964-09-02", TargetKind.DATE) == "1964-09-02"
    assert convert("9 Sept 1964", TargetKind.DATE) == "1964-09-09"
    assert convert("Dune", TargetKind.NUMBER) is None


COLUMNS = ("position:string", "title:string", "duration:number")
TRACK = {"position": "A1", "title": "So What", "duration": 536}


def test_a_group_takes_the_columns_it_has() -> None:
    """A row keeps what the group's columns hold; a row with none of it is left out."""
    rows = convert(
        [TRACK, {"label": "no such column"}, "not a row"], TargetKind.GROUP, COLUMNS
    )

    assert rows == [TRACK]


def test_a_text_column_shows_a_length_as_clock_time() -> None:
    """A group whose length column is text still reads as a length."""
    rows = convert([TRACK], TargetKind.GROUP, ("duration:string",))

    assert rows == [{"duration": "8:56"}]


def test_a_number_column_takes_only_numbers() -> None:
    """Words are not made into numbers."""
    assert convert([TRACK], TargetKind.GROUP, ("title:number",)) is None
    assert convert("So What", TargetKind.GROUP, COLUMNS) is None


@pytest.mark.parametrize(
    ("row", "line"),
    [
        (TRACK, "A1. So What (8:56)"),
        ({"title": "Untimed"}, "Untimed"),
        ({"title": "Long", "duration": 3723}, "Long (1:02:03)"),
    ],
)
def test_a_list_or_text_field_takes_a_row_as_its_line(
    row: dict[str, object], line: str
) -> None:
    """A field that is not a group gets one line a track."""
    assert convert([row], TargetKind.ORDERED_LIST) == [line]
    assert convert([row], TargetKind.TEXT) == line


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("3:27", 207), ("1:02:03", 3723), (" 0:05 ", 5), ("", None), ("3m", None)],
)
def test_clock_time_is_read_as_seconds(text: str, seconds: int | None) -> None:
    """Only `m:ss` and `h:mm:ss`."""
    assert clock_seconds(text) == seconds
