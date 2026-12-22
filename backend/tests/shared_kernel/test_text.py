from app.shared_kernel.text import (
    fold,
    fuzzy_length,
    is_fuzzy_match,
    matches_text,
    numbered_words,
)


def test_fold_ignores_case_and_accents() -> None:
    """Folding drops case and accents."""
    assert fold("CAFÉ") == fold("cafe") == "cafe"


def test_fuzzy_length_counts_letters_only() -> None:
    """Numbers and punctuation do not make a query long enough to match loosely."""
    assert fuzzy_length("  Blade Runer 2049 ") == 10
    assert fuzzy_length("0.25") == 0
    assert fuzzy_length("café") == 4


def test_numbered_words_are_the_words_holding_a_digit() -> None:
    """Only words with a digit in them must match exactly."""
    assert numbered_words("Blade Runner 2049 Part2 x") == ["2049", "part2"]
    assert numbered_words("no numbers") == []


def test_a_number_is_never_a_typo() -> None:
    """A close match holds every number of the query as a whole word."""
    assert is_fuzzy_match("blade runer 2049", "Blade Runner 2049")
    assert not is_fuzzy_match("blade runer 2049", "Blade Runner 2077")
    assert not is_fuzzy_match("episode 3", "Episode 2")


def test_matches_text_finds_a_close_field_despite_a_typo_only_in_close() -> None:
    """Fields named in `close` allow a typo; the others must hold the text."""
    assert matches_text("hobit", close=("The Hobbit",))
    assert not matches_text("hobit", "The Hobbit")
    assert matches_text("episod 3", close=("Episode 3",))
    assert not matches_text("episode 2", close=("Episode 3",))
    assert matches_text("", close=("anything",))
    assert not matches_text("zebra", "a", close=(None, "b"))
