"""A location's schema accepts and refuses what the shared contract says."""

import json
from typing import Any

import pytest

from app.modules.graph.application._validate_attributes import validate_attributes
from app.modules.graph.application.field_kinds import kind_of
from app.modules.graph.domain.errors import InvalidAttributesError
from app.platform.shared_data import shared_data_path

CONTRACT = json.loads(
    shared_data_path("contracts/location-values.json").read_text(encoding="utf-8")
)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"where": CONTRACT["schema"]},
}


@pytest.mark.parametrize("value", CONTRACT["valid"])
def test_a_valid_location_is_accepted(value: dict[str, object]) -> None:
    """The frontend reads the same cases."""
    validate_attributes(SCHEMA, {"where": value})


@pytest.mark.parametrize("case", CONTRACT["invalid"])
def test_an_invalid_location_is_refused(case: dict[str, Any]) -> None:
    """The keyword is what the frontend words the message from."""
    with pytest.raises(InvalidAttributesError) as refused:
        validate_attributes(SCHEMA, {"where": case["value"]})

    keywords = {entry["keyword"] for entry in refused.value.validation_errors}
    assert case["keyword"] in keywords


def test_a_location_can_be_searched_by_place() -> None:
    """Its schema is read as a kind with conditions of its own."""
    assert kind_of(CONTRACT["schema"]) == "location"
