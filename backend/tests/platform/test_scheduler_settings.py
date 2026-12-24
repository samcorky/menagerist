"""Instance timezone, history limits and source tracking."""

import pytest
from pydantic import ValidationError

from app.platform.config import SchedulerSettings, get_scheduler_settings


def test_worker_heartbeat_timeout_default_and_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liveness expiry is positive, source-tracked and configurable in seconds."""
    name = "MENAGERIST_SCHEDULER_WORKER_HEARTBEAT_TIMEOUT"
    monkeypatch.delenv(name, raising=False)
    defaults = SchedulerSettings()
    assert defaults.worker_heartbeat_timeout == "300 s"
    assert defaults.worker_heartbeat_interval == "60 s"
    assert defaults.source_of("worker_heartbeat_timeout") == "default"
    monkeypatch.setenv(name, "120 s")
    monkeypatch.setenv("MENAGERIST_SCHEDULER_WORKER_HEARTBEAT_INTERVAL", "30 s")
    configured = SchedulerSettings()
    assert configured.worker_heartbeat_timeout == "120 s"
    assert configured.worker_heartbeat_interval == "30 s"
    assert configured.source_of("worker_heartbeat_interval") == "env"
    assert configured.source_of("worker_heartbeat_timeout") == "env"


@pytest.mark.parametrize("value", ["0 s", "-1 s", "invalid", "120"])
def test_worker_heartbeat_timeout_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    """Invalid expiry values fail during startup settings validation."""
    monkeypatch.setenv("MENAGERIST_SCHEDULER_WORKER_HEARTBEAT_TIMEOUT", value)
    with pytest.raises(ValidationError):
        SchedulerSettings()


@pytest.mark.parametrize(
    ("interval", "timeout"),
    [("0 s", "120 s"), ("1 s", "1 s"), ("120 s", "120 s"), ("121 s", "120 s")],
)
def test_heartbeat_interval_must_be_positive_and_shorter_than_timeout(
    interval: str,
    timeout: str,
) -> None:
    """A worker must be due to check in before diagnostics consider it stale."""
    with pytest.raises(ValidationError):
        SchedulerSettings(
            worker_heartbeat_interval=interval,
            worker_heartbeat_timeout=timeout,
        )


def test_history_limit_and_cached_getter(monkeypatch: pytest.MonkeyPatch) -> None:
    """History is configurable, positive and cached consistently with other groups."""
    monkeypatch.setenv("MENAGERIST_SCHEDULER_RUN_HISTORY_PER_JOB", "12")
    get_scheduler_settings.cache_clear()
    try:
        settings = get_scheduler_settings()
        assert settings.run_history_per_job == 12
        assert settings.source_of("run_history_per_job") == "env"
        assert get_scheduler_settings() is settings
    finally:
        get_scheduler_settings.cache_clear()
    monkeypatch.setenv("MENAGERIST_SCHEDULER_RUN_HISTORY_PER_JOB", "0")
    with pytest.raises(ValidationError):
        SchedulerSettings()


def test_default_history_and_frozen_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defaults are logged as defaults, and settings remain frozen."""
    monkeypatch.delenv("MENAGERIST_SCHEDULER_RUN_HISTORY_PER_JOB", raising=False)
    settings = SchedulerSettings()
    assert settings.run_history_per_job == 100
    assert settings.source_of("run_history_per_job") == "default"
    with pytest.raises(ValidationError):
        settings.run_history_per_job = 1  # type: ignore[misc]
