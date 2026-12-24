from pathlib import Path

import pytest
from pydantic import ValidationError

from app.platform.config import BackupSettings, MediaSettings, get_backup_settings


def test_defaults() -> None:
    """Backup defaults use the volume and take a backup before migrations."""
    settings = BackupSettings()
    assert settings.path == Path("/data/backups")
    assert settings.staging_path is None
    assert settings.before_migrate is True
    assert settings.keep_last == 7
    assert settings.pre_migration_keep == 3
    assert settings.max_upload_size == 8 * 1024**3


def test_reads_backup_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Backup limits do not collide with the media upload limit."""
    monkeypatch.setenv("MENAGERIST_BACKUP_PATH", "backups")
    monkeypatch.setenv("MENAGERIST_BACKUP_STAGING_PATH", "scratch")
    monkeypatch.setenv("MENAGERIST_BACKUP_BEFORE_MIGRATE", "false")
    monkeypatch.setenv("MENAGERIST_BACKUP_KEEP_LAST", "5")
    monkeypatch.setenv("MENAGERIST_BACKUP_PRE_MIGRATION_KEEP", "2")
    monkeypatch.setenv("MENAGERIST_BACKUP_MAX_UPLOAD_SIZE", "12345")
    monkeypatch.setenv("MENAGERIST_MEDIA_MAX_UPLOAD_SIZE", "42")
    get_backup_settings.cache_clear()
    try:
        settings = get_backup_settings()
        assert settings.path == Path("backups")
        assert settings.staging_path == Path("scratch")
        assert settings.before_migrate is False
        assert settings.keep_last == 5
        assert settings.pre_migration_keep == 2
        assert settings.max_upload_size == 12345
        assert settings is get_backup_settings()
    finally:
        get_backup_settings.cache_clear()


def test_schedule_defaults_and_empty_means_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Backups run daily, exports expire hourly, and an empty value disables a job."""
    defaults = BackupSettings()
    assert defaults.schedule == "0 3 * * *"
    assert defaults.prune_exports_schedule == "0 * * * *"
    monkeypatch.setenv("MENAGERIST_BACKUP_SCHEDULE", "")
    monkeypatch.setenv("MENAGERIST_BACKUP_PRUNE_EXPORTS_SCHEDULE", "30 * * * *")
    settings = BackupSettings()
    assert settings.schedule == ""
    assert settings.prune_exports_schedule == "30 * * * *"


@pytest.mark.parametrize("value", ["nonsense", "* * * *", "61 * * * *"])
def test_invalid_schedule_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """A malformed cron expression is a configuration error, not a silent no-op."""
    monkeypatch.setenv("MENAGERIST_BACKUP_SCHEDULE", value)
    with pytest.raises(ValidationError):
        BackupSettings()


def test_upload_limits_read_sizes_and_plain_byte_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A size such as `8 GiB` or a bare byte count both give bytes."""
    monkeypatch.setenv("MENAGERIST_BACKUP_MAX_UPLOAD_SIZE", "2 gib")
    monkeypatch.setenv("MENAGERIST_MEDIA_MAX_UPLOAD_SIZE", " 100 ")
    assert BackupSettings().max_upload_size == 2 * 1024**3
    assert MediaSettings().max_upload_size == 100


@pytest.mark.parametrize("bad", ["0 B", "0.9 B", "ten", "5 parsecs", "1.5"])
def test_upload_limits_reject_unreadable_or_empty_sizes(
    bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Text that is not a size, or is zero bytes, fails at startup."""
    monkeypatch.setenv("MENAGERIST_MEDIA_MAX_UPLOAD_SIZE", bad)
    with pytest.raises(ValidationError):
        MediaSettings()


@pytest.mark.parametrize(("text", "expected"), [("+100", 100), ("1_000", 1000)])
def test_upload_limit_keeps_the_number_forms_it_always_read(
    text: str, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A byte count written any way pydantic reads an integer still loads."""
    monkeypatch.setenv("MENAGERIST_MEDIA_MAX_UPLOAD_SIZE", text)
    assert MediaSettings().max_upload_size == expected
