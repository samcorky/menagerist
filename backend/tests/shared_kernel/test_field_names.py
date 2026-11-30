"""Finding the field a name means."""

from app.shared_kernel.field_names import name_index, plain


def test_a_name_is_compared_without_case_spaces_hyphens_or_underscores() -> None:
    """`Signed-On`, `signed_on` and `Signed on` are one name."""
    assert plain("Signed-On") == plain("signed_on") == plain("Signed on") == "signedon"


def test_a_key_is_found_by_its_key_or_its_title() -> None:
    """Either way of writing it finds the field."""
    index = name_index([("signed_on", "Date signed"), ("pos", "Position")])

    assert index[plain("Signed-On")] == "signed_on"
    assert index[plain("date signed")] == "signed_on"
    assert index[plain("POSITION")] == "pos"


def test_a_key_beats_a_title_and_a_title_beats_an_alias() -> None:
    """Where two things share a name, the key wins, then the title, then the alias."""
    index = name_index(
        [("title", "Name"), ("other", "Title")], {"name": ["title", "name"]}
    )

    assert index[plain("title")] == "title"
    assert index[plain("name")] == "title"


def test_aliases_give_a_target_other_names() -> None:
    """A built-in target is found under the names it usually goes by."""
    index = name_index([], {"description": ["Notes", "note"]})

    assert index == {"notes": "description", "note": "description"}
