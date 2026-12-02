"""Every job a module contributes explains itself to administrators."""

from typing import TYPE_CHECKING

from app.entrypoints.api.shared.job_catalogue import (
    CONTRIBUTIONS,
    build_catalogue,
    build_schedule_source,
    get_schedule_source,
    tunable_schedule_keys,
)
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.settings.domain.setting import SettingScope, StoredSetting

if TYPE_CHECKING:
    from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
        InMemorySettingValueRepository,
    )


def test_every_contributed_job_has_a_title_and_description() -> None:
    """The scheduled tasks page shows this copy, so a job cannot ship without it."""
    missing = [
        job.job_key
        for job in build_catalogue().registry.all()
        if not job.title.strip() or not job.description.strip()
    ]
    assert not missing, f"Jobs without a title and description: {missing}"


def test_each_contribution_adds_jobs_with_distinct_keys() -> None:
    """Contributions compose without clashing."""
    keys = [
        binding.definition.job_key
        for contribution in CONTRIBUTIONS
        for binding in contribution.bindings()
    ]
    assert len(keys) == len(set(keys)) > 0


def test_every_job_schedule_key_resolves_to_a_setting_or_a_supplied_value() -> None:
    """A key nobody supplies would only fail on the worker's first tick."""
    supplied = {
        key for contribution in CONTRIBUTIONS for key in contribution.schedules()
    }
    unresolved = [
        job.schedule_key
        for job in build_catalogue().registry.scheduled()
        if job.schedule_key not in supplied | tunable_schedule_keys()
    ]
    assert not unresolved, f"Schedule keys with no value: {unresolved}"


def test_only_tunable_settings_are_live() -> None:
    """Every task's own schedule is editable at runtime; the scheduler's own is not."""
    live = tunable_schedule_keys()
    for key in (
        "backup.schedule",
        "identity.purge_expired_schedule",
        "media.cleanup_schedule",
        "retention.purge_schedule",
    ):
        assert key in live
    assert "scheduling.prune_schedule" not in live


async def test_a_schedule_saved_by_another_process_is_seen_at_once(
    settings_store: InMemorySettingValueRepository,
) -> None:
    """Each process used to cache settings, and a save cleared only its own copy.

    Nothing is kept between requests or ticks any more, so the scheduled tasks page
    and the worker both see a schedule saved through any process at once (#1023).
    """
    key = "identity.purge_expired_schedule"
    worker = build_schedule_source()
    assert await worker.schedule_for(key) != "17 4 * * *"
    # Saved by another process: nothing here is told.
    await settings_store.save(
        StoredSetting.create(
            scope=SettingScope.INSTANCE,
            owner_id=None,
            key=key,
            value="17 4 * * *",
            updated_by=None,
        )
    )

    assert await get_schedule_source().schedule_for(key) == "17 4 * * *"
    assert await worker.schedule_for(key) == "17 4 * * *"


async def test_the_api_reads_a_source_turned_on_through_another_process(
    settings_store: InMemorySettingValueRepository,
) -> None:
    """Sources in the sidebar follow a source turned on, whichever process saved it."""
    from app.modules.enrichment.adapters.api.dependencies import get_provider_settings

    assert await get_provider_settings().is_enabled("open_library") is False
    await settings_store.save(
        StoredSetting.create(
            scope=SettingScope.INSTANCE,
            owner_id=None,
            key="enrichment_open_library.enabled",
            value=True,
            updated_by=None,
        )
    )

    assert await get_provider_settings().is_enabled("open_library") is True


def test_every_call_makes_a_new_settings_reader() -> None:
    """No reader is shared, so none can hold a value older than its own first read."""
    assert get_settings_reader() is not get_settings_reader()
