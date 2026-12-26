import uuid

import pytest

from app.shared_kernel.slug_rules import MAX_SLUG_LENGTH, derived_slug, given_slug


async def _derive(name: str, *held: str, reserved: frozenset[str] = frozenset()) -> str:
    async def is_held(slug: str) -> bool:
        return slug in held

    slug = await derived_slug(
        name, fallback="thing", is_held=is_held, reserved=reserved
    )
    return slug.value


async def test_a_derived_slug_takes_the_first_free_number() -> None:
    """One in use, reserved or shaped like an id is passed over."""
    an_id = str(uuid.uuid7())
    assert await _derive("My Shelf") == "my-shelf"
    assert await _derive("My Shelf", "my-shelf", "my-shelf-2") == "my-shelf-3"
    assert await _derive("New", reserved=frozenset({"new"})) == "new-2"
    assert await _derive(an_id) == f"{an_id}-2"
    assert await _derive("???", "thing") == "thing-2"


async def test_a_derived_slug_stays_within_the_limit_with_its_number() -> None:
    """A long name is cut short enough for the suffix, and never ends in a dash."""
    slug = await _derive("x" * 111 + " " + "y" * 200, "x" * 111)
    assert slug == "x" * 111 + "-2"
    assert len(slug) <= MAX_SLUG_LENGTH


def test_a_given_slug_is_normalised() -> None:
    """Up to the longest there may be."""
    assert given_slug("  My Shelf! ", noun="thing").value == "my-shelf"
    longest = "x" * MAX_SLUG_LENGTH
    assert given_slug(longest, noun="thing").value == longest


@pytest.mark.parametrize(
    ("value", "words"),
    [
        ("!!!", "A thing slug must contain letters or numbers."),
        ("x" * 121, "A thing slug can be up to 120 characters."),
        # Normalising can make text longer.
        ("ﬃ" * 60, "A thing slug can be up to 120 characters."),
        (
            "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
            "A thing slug cannot look like an id.",
        ),
        ("New", "'new' cannot be used as a thing slug."),
    ],
)
def test_a_slug_that_cannot_be_used_says_why(value: str, words: str) -> None:
    """In words for the person who typed it."""
    with pytest.raises(ValueError, match=words):
        given_slug(value, noun="thing", reserved=frozenset({"new"}))
