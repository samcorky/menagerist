"""`score` gives the shared relevance contract's answers."""

import json
from typing import Any

import pytest

from app.platform.shared_data import shared_data_path
from app.shared_kernel.text import ELSEWHERE, score

CONTRACT = json.loads(
    shared_data_path("contracts/search-relevance.json").read_text("utf-8")
)


def test_the_contract_names_the_elsewhere_tier() -> None:
    """A match in neither name nor description sorts as this."""
    assert CONTRACT["elsewhere"] == ELSEWHERE


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda c: c["name"])
def test_score_agrees_with_the_contract(case: dict[str, Any]) -> None:
    """Each case rates as the contract says."""
    found = score(case["query"], case["title"], case["description"], fuzzy=True)
    assert found == case["score"]
