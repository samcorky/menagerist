from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from app.modules.system.adapters.scheduling import jobs
from app.platform.config.release import ReleaseSettings
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.short_lived_store import InMemoryShortLivedStore

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def settings(*, enabled: bool, schedule: str = "20 5 * * *") -> ReleaseSettings:
    """Release settings as a deployment would supply them."""
    return ReleaseSettings(check_enabled=enabled, check_schedule=schedule)


@pytest.fixture
def release_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read the deployment switch from this test rather than the environment."""
    monkeypatch.setattr(jobs, "get_release_settings", lambda: settings(enabled=True))


def test_the_update_check_is_registered_with_its_deployment_schedule(
    release_settings: None,
) -> None:
    """The update check is registered with its deployment schedule."""
    contribution = jobs.system_job_contribution()

    keys = [binding.definition.job_key for binding in contribution.bindings()]
    assert keys == ["system.update_check", "system.sweep_short_lived"]
    assert contribution.schedules() == {
        "release.check_schedule": "20 5 * * *",
        "system.sweep_schedule": "10 * * * *",
    }


def test_a_turned_off_deployment_registers_no_update_check_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With checks off there is no cron to evaluate and no row to run by hand."""
    monkeypatch.setattr(jobs, "get_release_settings", lambda: settings(enabled=False))

    contribution = jobs.system_job_contribution()

    # Housekeeping has nothing to do with contacting anyone, so it stays.
    assert [b.definition.job_key for b in contribution.bindings()] == [
        "system.sweep_short_lived"
    ]
    assert contribution.schedules() == {"system.sweep_schedule": "10 * * * *"}


def test_an_empty_schedule_still_registers_the_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty schedule only stops the timer; Check now still works."""
    monkeypatch.setattr(
        jobs, "get_release_settings", lambda: settings(enabled=True, schedule="")
    )

    contribution = jobs.system_job_contribution()

    assert [b.definition.job_key for b in contribution.bindings()] == [
        "system.update_check",
        "system.sweep_short_lived",
    ]
    assert contribution.schedules()["release.check_schedule"] == ""


def test_the_sweep_job_is_titled_and_does_not_wait_for_setup() -> None:
    """Expired rows are tidied on a timer, before or after the first account exists."""
    bindings = {
        b.definition.job_key: b for b in jobs.system_job_contribution().bindings()
    }
    binding = bindings["system.sweep_short_lived"]

    assert binding.handler is jobs.sweep_short_lived
    assert binding.definition.title.strip()
    assert binding.definition.description.strip()
    assert not binding.definition.needs_setup_complete


async def test_the_sweep_job_empties_the_store_of_what_has_expired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run on its timer, it removes the expired rows however quiet the server is."""
    store = InMemoryShortLivedStore()
    monkeypatch.setattr(jobs, "get_short_lived_store", lambda: store)
    with time_machine.travel(NOW, tick=False) as clock:
        await store.put("n", "gone", 1, ttl=timedelta(minutes=1))
        await store.put("n", "kept", 2, ttl=timedelta(hours=1))
        clock.move_to(NOW + timedelta(minutes=5), tick=False)

        await jobs.sweep_short_lived(SYSTEM_ACTOR)

        assert await store.sweep() == 0
        assert await store.get("n", "kept") == 2
