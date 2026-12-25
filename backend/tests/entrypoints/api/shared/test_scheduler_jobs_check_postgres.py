"""The job health check costs the same however many jobs there are."""

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.scheduler_jobs_check import (
    ALL_KEYS,
    SchedulerJobsCheck,
)
from app.modules.scheduling.adapters.platform.reader_schedule_source import (
    ReaderScheduleSource,
)
from app.modules.scheduling.domain.registry import JobRegistry
from app.modules.settings.adapters.persistence.unit_of_work import create_settings_uow
from app.modules.settings.adapters.platform.deployment_catalogue import (
    deployment_catalogue,
)
from app.modules.settings.application.settings_reader import CachedSettingsReader
from app.modules.system.domain.readiness import CheckStatus
from app.platform.config.backup import get_backup_settings
from app.shared_kernel.jobs import JobDefinition

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


@pytest.fixture
async def factory(postgres_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions on the migrated database."""
    engine = create_async_engine(postgres_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.parametrize("jobs", [2, 20])
async def test_the_check_runs_three_queries_for_any_number_of_jobs(
    factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    jobs: int,
) -> None:
    """One read each for the schedules, the recent runs and the run times."""
    # A schedule the deployment sets is answered without reading the saved ones.
    monkeypatch.delenv("MENAGERIST_BACKUP_SCHEDULE", raising=False)
    get_backup_settings.cache_clear()
    check = SchedulerJobsCheck(
        factory,
        registry=JobRegistry(
            JobDefinition(
                job_key=f"job.{number}",
                schedule_key="backup.schedule",
                stale_after_intervals=2,
            )
            for number in range(jobs)
        ),
        schedules=ReaderScheduleSource(
            lambda: CachedSettingsReader(
                deployment_catalogue(), lambda: create_settings_uow(factory)
            ),
            live={"backup.schedule"},
            static={},
        ),
    )
    queries: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        queries.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        rows = await check.run()
    finally:
        event.remove(Engine, "before_cursor_execute", record)

    assert tuple(rows) == ALL_KEYS
    assert all(row.status is CheckStatus.PASS for row in rows.values())
    assert len([sql for sql in queries if " FROM " in sql.replace("\n", " ")]) == 3
