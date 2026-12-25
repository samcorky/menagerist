"""Read the instance-wide numbers a metrics scrape reports, across the modules."""

import asyncio
import shutil
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import text

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.identity.adapters.persistence.unit_of_work import build_identity_repos
from app.modules.identity.application.assess_sign_in_protection import (
    AssessSignInProtection,
    AssessSignInProtectionQuery,
)
from app.modules.system.domain.metrics import (
    JobRunCount,
    JobSuccess,
    MetricsSnapshot,
    SignInLocks,
    StorageFree,
)
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_JOB_RUNS = text("""
    SELECT job_key, status, count(*) FROM job_runs
    GROUP BY job_key, status ORDER BY job_key, status
""")
_JOB_SUCCESSES = text("""
    SELECT job_key, max(finished_at) FROM job_runs
    WHERE status = 'succeeded' AND finished_at IS NOT NULL
    GROUP BY job_key ORDER BY job_key
""")
_ITEMS = text("SELECT count(*) FROM nodes WHERE deleted_at IS NULL")
_USERS = text("SELECT count(*) FROM users")
_MEDIA_BYTES = text("SELECT coalesce(sum(size), 0) FROM media_assets")
_DATABASE_BYTES = text("SELECT pg_database_size(current_database())")
_HEARTBEAT = text("SELECT max(heartbeat_at) FROM worker_heartbeats")


def _free_bytes(directories: Mapping[str, Path]) -> tuple[StorageFree, ...]:
    """Free space for each area whose directory exists; no file is written."""
    found = []
    for area, path in directories.items():
        try:
            free = shutil.disk_usage(path).free
        except OSError:
            continue
        found.append(StorageFree(area=area, free_bytes=free))
    return tuple(found)


class SqlMetricsReader:
    """Counts and sizes read straight from the tables, in one short session.

    It reads other modules' tables by name, so it sits with the bridges and is not
    part of any one module. Every figure is a total: nothing is grouped by person,
    item or path.
    """

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        directories: Callable[[], Mapping[str, Path]],
    ) -> None:
        self._factory = factory
        self._directories = directories

    async def read(self) -> MetricsSnapshot:
        """Run the queries and return the snapshot."""
        async with self._factory() as session:
            runs = (await session.execute(_JOB_RUNS)).all()
            successes = (await session.execute(_JOB_SUCCESSES)).all()
            items = (await session.execute(_ITEMS)).scalar_one()
            users = (await session.execute(_USERS)).scalar_one()
            media = (await session.execute(_MEDIA_BYTES)).scalar_one()
            database = (await session.execute(_DATABASE_BYTES)).scalar_one()
            heartbeat = (await session.execute(_HEARTBEAT)).scalar_one()
            protection = await AssessSignInProtection(
                build_identity_repos(session), get_access_guard()
            ).handle(AssessSignInProtectionQuery(now=datetime.now(UTC)), SYSTEM_ACTOR)
        storage = await asyncio.to_thread(_free_bytes, self._directories())
        return MetricsSnapshot(
            job_runs=tuple(
                JobRunCount(job=job, status=status, count=count)
                for job, status, count in runs
            ),
            job_last_success=tuple(JobSuccess(job=job, at=at) for job, at in successes),
            items=items,
            users=users,
            media_bytes=int(media),
            database_bytes=database,
            sign_in_locks=SignInLocks(
                accounts=protection.locked_accounts,
                unknown_names=protection.unknown_names,
                addresses=protection.locked_addresses,
            ),
            worker_last_heartbeat=heartbeat,
            storage_free=storage,
        )
