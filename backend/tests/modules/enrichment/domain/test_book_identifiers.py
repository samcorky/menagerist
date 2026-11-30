import pytest

from app.modules.enrichment.domain.book_identifiers import normalise_isbn, publish_year


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("978-0-14-032872-1", "9780140328721"),
        ("9780140328721", "9780140328721"),
        ("0 14 032872 6", "0140328726"),
        ("080442957x", "080442957X"),
        ("080442957X", "080442957X"),
        ("  978 0 14 032872 1  ", "9780140328721"),
        ("ISBN 978-0-14-032872-1", "9780140328721"),
        ("ISBN: 0140328726", "0140328726"),
        ("isbn-13: 978-0-14-032872-1", "9780140328721"),
        ("ISBN-10 0-14-032872-6", "0140328726"),
        (
            "978\u20110\u201114\u2011032872\u20111",
            "9780140328721",
        ),  # non-breaking hyphens
        ("978\u20130\u201314\u2013032872\u20131", "9780140328721"),  # en dashes
        (
            "\uff19\uff17\uff18\uff10\uff11\uff14\uff10\uff13\uff12\uff18\uff17\uff12\uff11",
            "9780140328721",
        ),  # full width
    ],
)
def test_an_isbn_as_people_write_it_is_reduced_to_its_digits(
    text: str, expected: str
) -> None:
    """Hyphens and spaces are dropped, and an ISBN-10 check digit X is upper case."""
    assert normalise_isbn(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "9780140328722",  # ISBN-13 with a wrong check digit
        "0140328727",  # ISBN-10 with a wrong check digit
        "12345",
        "978014032872",  # twelve digits
        "Fantastic Mr Fox",
        "",
        "   ",
        "97801403287X1",  # X only ends an ISBN-10
        "\u0669\u0667\u0668\u0660\u0661\u0664\u0660\u0663\u0662\u0668\u0667\u0662\u0661",
    ],
)
def test_text_that_is_not_a_valid_isbn_is_not_one(text: str) -> None:
    """Wrong length, wrong check digit and plain words are not ISBNs."""
    assert normalise_isbn(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("October 1, 1988", 1988),
        ("1985", 1985),
        ("c1999", 1999),
        ("Spring 2004", 2004),
        ("1066 BC", 1066),
        ("12345", None),
        ("0999", None),
        ("", None),
        (None, None),
    ],
)
def test_a_year_is_found_in_a_free_text_publish_date(
    text: str | None, expected: int | None
) -> None:
    """The first run of exactly four digits between 1000 and 2999 is the year."""
    assert publish_year(text) == expected
