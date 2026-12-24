"""The scheduled purge of long-deleted content."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.entrypoints.api.shared import data_jobs
from app.entrypoints.api.shared.purge_deleted import (
    PurgeDeletedContentCommand,
    PurgeDeletedContentResult,
)
from app.platform.config.retention import RetentionSettings
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    import pytest

    from app.shared_kernel.actor import Actor


class _Purge:
    """Records what it is asked to purge."""

    def __init__(self) -> None:
        self.commands: list[PurgeDeletedContentCommand] = []
        self.actors: list[Actor] = []

    async def handle(
        self, command: PurgeDeletedContentCommand, actor: Actor
    ) -> PurgeDeletedContentResult:
        await asyncio.sleep(0)
        self.commands.append(command)
        self.actors.append(actor)
        return PurgeDeletedContentResult(items=0, connections=0, collections=0)


def test_it_contributes_one_titled_job_that_by_hand_can_only_be_a_dry_run() -> None:
    """A permanent deletion runs only on a schedule; by hand it only counts."""
    [binding] = data_jobs.data_job_contribution().bindings()
    job = binding.definition
    assert job.job_key == "data.purge_deleted"
    assert job.schedule_key == "retention.purge_schedule"
    assert job.run_now_allowed is True
    assert job.run_now_requires == {"dry_run": True}
    assert set(job.input_properties()) == {"dry_run", "older_than_days"}
    assert job.arguments_with_defaults({}) == {"dry_run": False, "older_than_days": 0}
    assert job.title.strip()
    assert "Recently deleted" in job.description
    assert binding.handler is data_jobs.purge_deleted_content


async def test_it_purges_what_was_deleted_before_the_retention_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cutoff is the configured retention, and nothing is only counted."""
    purge = _Purge()
    monkeypatch.setattr(data_jobs, "build_purge_deleted_content", lambda: purge)
    monkeypatch.setattr(
        data_jobs,
        "get_retention_settings",
        lambda: RetentionSettings(deleted_ttl="14 days"),
    )

    before = datetime.now(UTC)
    result = await data_jobs.purge_deleted_content(SYSTEM_ACTOR)
    after = datetime.now(UTC)

    [command] = purge.commands
    assert purge.actors == [SYSTEM_ACTOR]
    assert command.dry_run is False
    assert before - timedelta(days=14) <= command.older_than
    assert command.older_than <= after - timedelta(days=14)
    assert result.message == "Nothing deleted more than 14 days ago to remove."


def test_the_job_is_off_unless_a_schedule_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Out of the box nothing is permanently deleted on a timer."""
    monkeypatch.setattr(
        data_jobs, "get_retention_settings", lambda: RetentionSettings()
    )
    assert data_jobs.data_job_contribution().schedules() == {
        "retention.purge_schedule": ""
    }
    assert RetentionSettings(purge_schedule="30 4 * * *").purge_schedule == "30 4 * * *"


async def test_a_dry_run_with_another_age_counts_and_says_what_would_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run's own age and dry run win, and the summary is worded as a plan."""

    class Counting(_Purge):
        async def handle(
            self, command: PurgeDeletedContentCommand, actor: Actor
        ) -> PurgeDeletedContentResult:
            await super().handle(command, actor)
            return PurgeDeletedContentResult(items=12, connections=1, collections=0)

    purge = Counting()
    monkeypatch.setattr(data_jobs, "build_purge_deleted_content", lambda: purge)
    monkeypatch.setattr(
        data_jobs,
        "get_retention_settings",
        lambda: RetentionSettings(deleted_ttl="14 days"),
    )

    result = await data_jobs.purge_deleted_content(
        SYSTEM_ACTOR, arguments={"dry_run": True, "older_than_days": 7}
    )

    [command] = purge.commands
    assert command.dry_run is True
    assert command.older_than >= datetime.now(UTC) - timedelta(days=7, minutes=1)
    assert result.message == (
        "Would remove 12 items and 1 connection, deleted more than 7 days ago."
    )
    assert result.counts["items"] == 12


async def test_a_real_run_says_what_it_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same summary, in the past tense."""

    class Removing(_Purge):
        async def handle(
            self, command: PurgeDeletedContentCommand, actor: Actor
        ) -> PurgeDeletedContentResult:
            await super().handle(command, actor)
            return PurgeDeletedContentResult(items=2, connections=0, collections=1)

    monkeypatch.setattr(data_jobs, "build_purge_deleted_content", Removing)
    monkeypatch.setattr(
        data_jobs,
        "get_retention_settings",
        lambda: RetentionSettings(deleted_ttl="30 days"),
    )

    result = await data_jobs.purge_deleted_content(SYSTEM_ACTOR)

    assert (
        result.message
        == "Removed 2 items and 1 collection, deleted more than 30 days ago."
    )
