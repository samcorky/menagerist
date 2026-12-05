"""The schema a field added outside the editor gets, as the editor would give it."""

import json

import pytest

from app.platform.shared_data import shared_data_path
from app.shared_kernel.field_shapes import property_for

CASES = json.loads(
    shared_data_path("contracts/new-field-schemas.json").read_text(encoding="utf-8")
)["fields"]


@pytest.mark.parametrize("case", CASES, ids=[case["kind"] for case in CASES])
def test_a_new_field_has_the_shape_the_editor_gives_it(case: dict[str, object]) -> None:
    """The frontend reads the same cases."""
    assert property_for(str(case["kind"]), "Label") == case["schema"]


def test_a_kind_that_cannot_be_added_is_refused() -> None:
    """Only the kinds in the contract."""
    with pytest.raises(KeyError):
        property_for("money", "Label")
