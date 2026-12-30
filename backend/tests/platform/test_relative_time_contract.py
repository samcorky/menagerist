"""Times relative to now, worded as the web app words them (the shared contract)."""

import json
from datetime import datetime
from typing import Any

import pytest

from app.platform.relative_time import (
    describe_expiry,
    expires_soon,
    format_relative_time,
)
from app.platform.shared_data import shared_data_path

pytestmark = pytest.mark.fast

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/relative-time.json").read_text(encoding="utf-8")
)
NOW = datetime.fromisoformat(CONTRACT["now"])


@pytest.mark.parametrize("case", CONTRACT["past"], ids=lambda case: str(case["value"]))
def test_past_times_read_as_on_the_web_app(case: dict[str, str]) -> None:
    """The same words as `formatRelativeTime`."""
    assert format_relative_time(case["value"], NOW) == case["expected"]


@pytest.mark.parametrize(
    "case", CONTRACT["expiry"], ids=lambda case: str(case["expires_at"])
)
def test_expiry_reads_as_on_the_web_app(case: dict[str, Any]) -> None:
    """The same words as `describeExpiry`, and the same `expiresSoon`."""
    assert describe_expiry(case["expires_at"], NOW) == case["expected"]
    assert expires_soon(case["expires_at"], NOW) is case["soon"]


def test_a_datetime_and_a_naive_time_are_read_too() -> None:
    """Callers pass datetimes; a time without a zone is read as UTC."""
    assert format_relative_time(datetime(2024, 3, 15, 10, 0), NOW) == (
        "about 2 hours ago"
    )
    assert describe_expiry("soon", NOW) == "soon"
    assert expires_soon("soon", NOW) is False
    assert expires_soon(None, NOW) is False
