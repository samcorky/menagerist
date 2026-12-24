import pytest
from pydantic import ValidationError

from app.platform.config import RetentionSettings, get_retention_settings


def test_default_is_thirty_days() -> None:
    """Deleted content stays recoverable for 30 days unless configured."""
    assert RetentionSettings().deleted_ttl == "30 days"


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The retention comes from `MENAGERIST_RETENTION_DELETED_TTL`."""
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", "7 days")
    get_retention_settings.cache_clear()
    try:
        assert get_retention_settings().deleted_ttl == "7 days"
    finally:
        get_retention_settings.cache_clear()


@pytest.mark.parametrize("value", ["0 days", "-5 days", "12 h"])
def test_below_one_day_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """The minimum retention is one day."""
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", value)
    with pytest.raises(ValidationError):
        RetentionSettings()


def test_one_day_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """One day is the smallest allowed retention."""
    monkeypatch.setenv("MENAGERIST_RETENTION_DELETED_TTL", "1 days")
    assert RetentionSettings().deleted_ttl == "1 days"
