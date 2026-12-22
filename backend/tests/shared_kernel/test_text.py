from app.shared_kernel.text import fold, fuzzy_length


def test_fold_ignores_case_and_accents() -> None:
    """Folding drops case and accents."""
    assert fold("CAFÉ") == fold("cafe") == "cafe"


def test_fuzzy_length_counts_letters_only() -> None:
    """Numbers and punctuation do not make a query long enough to match loosely."""
    assert fuzzy_length("  Blade Runer 2049 ") == 10
    assert fuzzy_length("0.25") == 0
    assert fuzzy_length("café") == 4
