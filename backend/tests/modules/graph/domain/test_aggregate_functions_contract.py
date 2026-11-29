"""The aggregate rules the frontend repeats are pinned by one shared contract.

The "Add a total" menu offers a function for a kind of field, and Home keeps measures
in a setting. The server must accept exactly what the contract lists, or the menu
offers a combination the server refuses (or hides one it accepts).
"""

import json
from typing import Any

import pytest

from app.modules.graph.domain.aggregate import GROUPABLE_KINDS, KINDS_BY_FUNCTION
from app.platform.shared_data import shared_data_path
from app.shared_kernel.measure_shape import (
    FUNCTIONS,
    MEASURE_KEYS,
    measure_shape_problem,
)

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/aggregate-functions.json").read_text("utf-8")
)


def test_each_function_reads_the_kinds_the_contract_lists() -> None:
    """The server's table is the contract's, with `null` for any kind."""
    server = {
        fn: None if kinds is None else sorted(kinds)
        for fn, kinds in KINDS_BY_FUNCTION.items()
    }
    assert server == CONTRACT["functions"]


def test_the_functions_and_measure_keys_are_the_contracts() -> None:
    """A new function or measure property is added to the contract first."""
    assert set(FUNCTIONS) == set(CONTRACT["functions"])
    assert sorted(MEASURE_KEYS) == CONTRACT["measure_keys"]


def test_the_groupable_kinds_are_the_contracts() -> None:
    """The kinds a screen may group by."""
    assert sorted(GROUPABLE_KINDS) == CONTRACT["groupable_kinds"]


@pytest.mark.parametrize("raw", CONTRACT["valid"], ids=json.dumps)
def test_a_valid_measure_has_no_problem(raw: dict[str, Any]) -> None:
    """Every valid measure in the contract is well formed."""
    assert measure_shape_problem(raw) is None


@pytest.mark.parametrize(
    "case", CONTRACT["invalid"], ids=lambda c: json.dumps(c["measure"])
)
def test_an_invalid_measure_gives_the_contracts_problem(case: dict[str, Any]) -> None:
    """Every invalid measure in the contract is refused, with that problem."""
    problem = measure_shape_problem(case["measure"])
    assert problem is not None
    assert case["error"] in problem
