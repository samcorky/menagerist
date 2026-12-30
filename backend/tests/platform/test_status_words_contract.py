"""Readiness checks read as on the status page, and sizes as on the web app."""

import json
from typing import Any

import pytest

from app.platform.cli_output import format_bytes
from app.platform.shared_data import shared_data_path
from app.platform.status_words import format_group, format_label, format_observed_value

pytestmark = pytest.mark.fast


def _contract(name: str) -> dict[str, Any]:
    path = shared_data_path(f"contracts/{name}")
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


STATUS = _contract("status-checks.json")
SIZES = _contract("sizes.json")


@pytest.mark.parametrize(
    "case", STATUS["shown"], ids=lambda c: f"{c['unit']}:{c['value']}"
)
def test_values_read_as_on_the_status_page(case: dict[str, Any]) -> None:
    """The same words as `formatObservedValue`."""
    assert format_observed_value(case["value"], case["unit"]) == case["shown"]


@pytest.mark.parametrize("case", STATUS["labels"], ids=lambda c: c["key"])
def test_check_keys_read_as_on_the_status_page(case: dict[str, str]) -> None:
    """The same group and name as `formatGroup` and `formatLabel`."""
    group, name = case["key"].split(":")
    assert (format_group(group), format_label(name)) == (case["group"], case["label"])


@pytest.mark.parametrize("case", SIZES["cases"], ids=lambda c: str(c["bytes"]))
def test_sizes_read_as_on_the_web_app(case: dict[str, Any]) -> None:
    """The same words as `formatSize`."""
    assert format_bytes(case["bytes"]) == case["shown"]


def test_every_sample_check_value_can_be_read() -> None:
    """Each check the backend reports reads as something, never an error."""
    for check in STATUS["checks"]:
        assert format_observed_value(check["sample"], check["unit"])
