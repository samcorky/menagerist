"""A view's name, by the contract the frontend's tests read too."""

import json
import uuid
from typing import Any

import pytest

from app.modules.views.domain.errors import InvalidViewError
from app.modules.views.domain.view import View, ViewKind
from app.platform.shared_data import shared_data_path
from app.shared_kernel.slug import Slug

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/view-names.json").read_text(encoding="utf-8")
)


def _named(case: dict[str, Any]) -> View:
    return View.create(
        name=case["name"] * case.get("repeat", 1),
        slug=Slug("a"),
        owner_id=uuid.uuid7(),
        kind=ViewKind.MAP,
        setup={},
    )


@pytest.mark.parametrize("case", CONTRACT["valid"], ids=str)
def test_a_name_is_kept_without_the_spaces_round_it(case: dict[str, Any]) -> None:
    """Up to 120 characters of any kind."""
    kept = case.get("kept", case["name"] * case.get("repeat", 1))
    assert _named(case).name == kept


@pytest.mark.parametrize("case", CONTRACT["invalid"], ids=str)
def test_a_name_with_nothing_in_it_or_too_much_is_refused(case: dict[str, Any]) -> None:
    """The same names the dialog does not take."""
    with pytest.raises(InvalidViewError, match="1 to 120"):
        _named(case)
