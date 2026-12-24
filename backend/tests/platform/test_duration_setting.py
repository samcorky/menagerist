import os
import subprocess
import sys
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated

import pytest
import structlog.testing
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings

from app.platform.config import BackupSettings, IdentitySettings, RetentionSettings
from app.platform.config._types import Duration, within
from app.platform.units import duration_of, normalise_duration

if TYPE_CHECKING:
    from pathlib import Path


class _Settings(BaseSettings):
    span: Annotated[Duration, within("1 h", "30 days")] = Field(default="24 h")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2 days", timedelta(days=2)),
        ("12h", timedelta(hours=12)),
        (" 90 MIN ", timedelta(minutes=90)),
        ("1.5 h", timedelta(minutes=90)),
        ("0.5 s", timedelta(milliseconds=500)),
        ("0 s", timedelta()),
        ("0.0000001 s", timedelta()),
    ],
)
def test_a_time_reads_as_a_timedelta_exact_to_the_microsecond(
    text: str, expected: timedelta
) -> None:
    """Fractions are kept, not rounded to whole seconds."""
    assert duration_of(text) == expected


def test_a_time_is_kept_with_the_unit_it_was_written_in() -> None:
    """`12H` is kept as `12 h`, and `2 days` is not turned into 48 hours."""
    assert normalise_duration("12H") == "12 h"
    assert normalise_duration("2DAYS") == "2 days"


def test_a_time_inside_its_limits_is_kept() -> None:
    """The kept text is the normalised one."""
    assert _Settings(span="2DAYS").span == "2 days"


@pytest.mark.parametrize(
    "text", ["30 min", "31 days", "24", "2 weeks", "soon", "1000000000 days"]
)
def test_a_time_outside_its_limits_or_unreadable_is_refused(text: str) -> None:
    """Too short, too long, with no unit, or in a unit that does not exist."""
    with pytest.raises(ValidationError):
        _Settings(span=text)


def test_the_export_lifetime_is_between_an_hour_and_ten_years() -> None:
    """A value too long to subtract from a date is refused, not stored."""
    assert BackupSettings(user_export_ttl="3650 days").user_export_ttl == "3650 days"
    for text in ("30 min", "3651 days", "900000 days", "1000000000 days"):
        with pytest.raises(ValidationError):
            BackupSettings(user_export_ttl=text)


def test_a_time_too_long_for_a_timedelta_is_a_value_error() -> None:
    """The conversion says so, rather than overflowing."""
    with pytest.raises(ValueError, match="too long"):
        duration_of("1000000000 days")


def test_the_settings_import_without_the_shared_data_directory(
    tmp_path: Path,
) -> None:
    """Limits are read when a value is checked, so importing needs no units file.

    The image dumps its API schema in a build step where the shared directory is not
    set; reading the file while the settings classes were defined broke that.
    """
    env = {**os.environ, "MENAGERIST_SHARED_DIR": str(tmp_path / "missing")}
    done = subprocess.run(
        [sys.executable, "-c", "import app.platform.config"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("value", ["36 h", "1.5 days"])
def test_a_time_applied_in_whole_days_refuses_a_part_of_a_day(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """`36 h` would be dropped to a day, so it is refused."""
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", value)
    with pytest.raises(ValidationError, match="whole number of days"):
        RetentionSettings()
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", "48 h")
    assert RetentionSettings().deleted_ttl == "48 h"


def test_an_old_variable_that_is_still_set_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A renamed setting that is still in the environment is not silently ignored."""
    monkeypatch.setenv("MENAGERIST_IDENTITY_SESSION_TTL_HOURS", "8")
    with structlog.testing.capture_logs() as logs:
        IdentitySettings()
    assert {
        "event": "retired_setting",
        "variable": "MENAGERIST_IDENTITY_SESSION_TTL_HOURS",
        "use_instead": "MENAGERIST_IDENTITY_SESSION_TTL",
        "log_level": "warning",
    } in logs
