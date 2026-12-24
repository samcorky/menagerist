import os
import subprocess
import sys
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated

import pytest
from pydantic import Field, TypeAdapter, ValidationError
from pydantic_settings import BaseSettings

from app.platform.config import BackupSettings, RetentionSettings
from app.platform.config._discovery import discover
from app.platform.config._fields import inline_schema, time_limits
from app.platform.config._reference import (
    _with_type_hints,
    build_sections,
    render_env_example,
)
from app.platform.config._types import Duration, DurationConstraints
from app.platform.units import duration_of, normalise_duration

if TYPE_CHECKING:
    from pathlib import Path


class _Settings(BaseSettings):
    span: Annotated[Duration, DurationConstraints(ge="1 h", le="30 days")] = Field(
        default="24 h"
    )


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
def test_a_time_that_must_be_a_multiple_refuses_a_part_of_one(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """`36 h` would be dropped to a day, so it is refused."""
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", value)
    with pytest.raises(ValidationError, match="multiple of 1 days"):
        RetentionSettings()
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", "48 h")
    assert RetentionSettings().deleted_ttl == "48 h"


def test_constraints_that_limit_nothing_are_refused() -> None:
    """Constraints with no limit are a mistake, so declaring them fails."""
    with pytest.raises(ValueError, match="at least one limit"):
        DurationConstraints()


@pytest.mark.parametrize(
    ("constraints", "text", "message"),
    [
        (DurationConstraints(ge="1 h"), "30 min", "at least 1 h"),
        (DurationConstraints(le="1 h"), "90 min", "at most 1 h"),
        (DurationConstraints(ge="1 h", le="2 h"), "3 h", "between 1 h and 2 h"),
        (DurationConstraints(multiple_of="1 h"), "90 min", "multiple of 1 h"),
    ],
)
def test_each_limit_is_named_in_its_message(
    constraints: DurationConstraints, text: str, message: str
) -> None:
    """The message says which limit was missed, in the units it was written in."""
    with pytest.raises(ValueError, match=message):
        constraints.check(text)


def test_the_limits_are_written_to_the_property_schema() -> None:
    """The generated reference reads them from `x-menagerist`, with the type's own."""
    adapter = TypeAdapter(
        Annotated[Duration, DurationConstraints(ge="1 h", le="30 days")]
    )
    assert inline_schema(adapter.json_schema())["x-menagerist"] == {
        "kind": "units",
        "units": "duration",
        "ge": "1 h",
        "le": "30 days",
    }


@pytest.mark.parametrize(
    ("hints", "phrases"),
    [
        ({"ge": "1 h"}, ["at least 1 h"]),
        ({"le": "2 days"}, ["at most 2 days"]),
        ({"ge": "1 h", "le": "30 days"}, ["between 1 h and 30 days"]),
        (
            {"ge": "1 days", "multipleOf": "1 days"},
            ["at least 1 day", "a multiple of 1 day"],
        ),
        ({"ge": "0 h"}, []),
        ({"ge": "0.0 s", "le": "5 s"}, ["at most 5 s"]),
    ],
)
def test_the_limits_read_as_phrases(hints: dict[str, str], phrases: list[str]) -> None:
    """One day reads as `1 day`, and a zero floor says nothing."""
    assert time_limits(hints) == phrases


def test_a_setting_s_limits_end_its_description() -> None:
    """The settings page shows the description, so the limits are added to it."""
    specs = {spec.key: spec for spec in discover([BackupSettings])}
    spec = specs["backup.user_export_ttl"]
    assert spec.description is not None
    assert spec.description.endswith("Between 1 h and 3650 days.")
    reference = render_env_example(build_sections([BackupSettings]))
    assert "between `1 h` and `3650 days`" in reference


def test_a_part_of_a_type_s_hints_are_read_with_the_field_s() -> None:
    """The reference reads a time setting as a time, with its limits."""
    sections = build_sections([RetentionSettings])
    allowed = next(
        e.allowed
        for sec in sections
        for e in sec.entries
        if e.env_name.endswith("DELETED_TTL")
    )
    assert "at least `1 day`" in allowed
    assert "a multiple of `1 day`" in allowed


class _Optional(BaseSettings):
    span: Annotated[Duration | None, DurationConstraints(ge="1 h")] = None


def test_a_time_that_may_be_unset_is_held_to_its_limits_only_when_given() -> None:
    """`None` passes; a time is still checked."""
    assert _Optional().span is None
    assert _Optional(span="2 h").span == "2 h"
    with pytest.raises(ValidationError, match="at least 1 h"):
        _Optional(span="10 min")


def test_a_time_that_may_be_unset_is_still_described_as_a_time() -> None:
    """The type's hints and the field's limits are both read through the `anyOf`."""
    schema = TypeAdapter(
        Annotated[Duration | None, DurationConstraints(ge="1 h")]
    ).json_schema()
    described = _with_type_hints(schema)
    member = next(m for m in described["anyOf"] if m.get("type") != "null")
    assert member["x-menagerist"]["units"] == "duration"
    assert "x-menagerist" not in described
