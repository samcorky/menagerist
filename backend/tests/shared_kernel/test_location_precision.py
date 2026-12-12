"""A place leaves the app as precisely as the shared contract says."""

import json
from typing import Any

import pytest

from app.platform.shared_data import shared_data_path
from app.shared_kernel.location_precision import reduce_place, reduce_places

CONTRACT = json.loads(
    shared_data_path("contracts/location-values.json").read_text(encoding="utf-8")
)
HOME = {"lat": 51.507351, "lon": -0.127758, "label": "Home"}
SPOT = {"x-menagerist": {"kind": "location", "precision": "1km"}}


@pytest.mark.parametrize("case", CONTRACT["precision"])
def test_a_place_is_reduced_as_the_contract_says(case: dict[str, Any]) -> None:
    """Each case of the contract, which the frontend reads too."""
    assert reduce_place(case["value"], case["precision"]) == case["shown"]


@pytest.mark.parametrize(
    "value", [None, "Here", {"label": "Here"}, {"lat": "1", "lon": 2}]
)
def test_what_holds_no_point_is_left_alone(value: object) -> None:
    """Nothing is made of a value with no point."""
    assert reduce_place(value, "1km") == value


def test_every_location_field_is_reduced_table_columns_included() -> None:
    """A key the schema does not name is kept as it is."""
    schema = {
        "properties": {
            "where": SPOT,
            "note": {"type": "string"},
            "stops": {
                "type": "array",
                "items": {"type": "object", "properties": {"at": SPOT}},
            },
        }
    }
    values = {
        "where": HOME,
        "note": "kept",
        "stops": [{"at": HOME}, "odd"],
        "other": HOME,
    }

    rounded = {"lat": 51.51, "lon": -0.13}
    assert reduce_places(values, schema) == {
        "where": rounded,
        "note": "kept",
        "stops": [{"at": rounded}, "odd"],
        "other": HOME,
    }
    assert reduce_places(values, None) == values
