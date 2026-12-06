"""The kinds of field enrichment writes to, and converting for them."""

from app.modules.enrichment.domain.conversion import CHOICE_KINDS, TargetKind, convert
from app.shared_kernel.value_conversion import value_converters


def test_every_target_kind_has_a_converter_in_the_shared_registry() -> None:
    """A kind enrichment offers is never one nothing can convert to."""
    plain = set(TargetKind) - CHOICE_KINDS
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
