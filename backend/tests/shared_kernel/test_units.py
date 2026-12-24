"""Unit lists read a quantity the same way the settings page does.

`shared/contracts/units.json` is read here and by `frontend/tests/units.test.ts`.
"""

import json
from decimal import Decimal
from typing import Any

import pytest

from app.platform.shared_data import shared_data_path
from app.platform.units import data_size_bytes, normalise_data_size, shipped_unit_lists
from app.shared_kernel.units import (
    Unit,
    UnitList,
    normalise_quantity,
    parse_quantity,
    to_base,
)

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/units.json").read_text(encoding="utf-8")
)
CASES = CONTRACT["lists"]["data_size"]
LISTS = shipped_unit_lists()


@pytest.mark.parametrize("case", CASES["accepts"], ids=lambda c: c["text"])
def test_a_size_is_kept_normalised_and_converts_to_bytes(case: dict[str, Any]) -> None:
    """Each shipped case reads as the contract says, in text and in bytes."""
    assert normalise_data_size(case["text"]) == case["normalised"]
    if "base" in case:
        assert data_size_bytes(case["text"]) == case["base"]


@pytest.mark.parametrize("text", CASES["rejects"])
def test_a_text_that_is_not_a_size_is_refused(text: str) -> None:
    """Bare numbers, unknown units, negatives and exponents are all refused."""
    with pytest.raises(ValueError, match="number and a unit"):
        normalise_data_size(text)


def test_the_message_names_the_units() -> None:
    """The error says which units are allowed."""
    with pytest.raises(ValueError, match=r"units: B, KiB, MiB, GiB, TiB"):
        parse_quantity("2 parsecs", LISTS["data_size"])


def test_the_first_unit_of_every_list_is_the_base() -> None:
    """Converting multiplies by the factor, so the first unit must be worth one."""
    assert all(lst.units[0].factor in (1, None) for lst in LISTS.values()), (
        "a list with factors starts at 1"
    )
    assert all(
        (u.factor is None) == (lst.units[0].factor is None)
        for lst in LISTS.values()
        for u in lst.units
    ), "a list has factors for every unit or for none"


def test_a_unit_without_a_factor_does_not_convert() -> None:
    """The cooking list only labels, so there is nothing to convert by."""
    with pytest.raises(ValueError, match="no factor"):
        to_base("2 tsp", LISTS["cooking"])


def test_a_list_converts_by_decimal_factors() -> None:
    """Mass is metric and imperial, so factors are not whole numbers."""
    assert to_base("2 kg", LISTS["mass"]) == 2000
    assert to_base("1 lb", LISTS["mass"]) == 453


def test_a_list_of_one_unit_still_words_its_example() -> None:
    """A list with one unit has no second-to-last unit to use as the example."""
    single = UnitList(
        name="count", units=(Unit(key="pcs", label="pcs", factor=Decimal(1)),)
    )

    with pytest.raises(ValueError, match="such as 2 pcs"):
        parse_quantity("x", single)
    assert to_base("3 PCS", single) == 3
    assert normalise_quantity("3 pcs", single) == "3 pcs"
