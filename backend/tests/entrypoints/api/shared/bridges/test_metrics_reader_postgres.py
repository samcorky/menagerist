"""The metrics scrape reads its totals from the real tables."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text

from app.entrypoints.api.shared.bridges.metrics_reader import SqlMetricsReader
from app.modules.system.domain.metrics import JobRunCount, JobSuccess, StorageFree

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

FINISHED = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)


class _Reuse:
    """A session factory that hands back the test's own session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> _Reuse:
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _reader(
    session: AsyncSession, directories: dict[str, Path] | None = None
) -> SqlMetricsReader:
    return SqlMetricsReader(_Reuse(session), lambda: directories or {})  # type: ignore[arg-type]


async def _run(session: AsyncSession, job: str, status: str, *, at: datetime) -> None:
    await session.execute(
        text("""
            INSERT INTO job_runs (id, job_key, scheduled_for, created_at, lane,
                                  overlap, status, finished_at)
            VALUES (:id, :job, :at, :at, 'default', 'skip', :status, :finished)
        """),
        {
            "id": uuid.uuid7(),
            "job": job,
            "at": at,
            "status": status,
            "finished": at if status == "succeeded" else None,
        },
    )


async def test_job_runs_are_counted_by_job_and_state(db_session: AsyncSession) -> None:
    """Counts group by job and status; the last success is the latest finish."""
    await _run(db_session, "backup", "succeeded", at=FINISHED)
    await _run(db_session, "backup", "succeeded", at=FINISHED.replace(hour=1))
    await _run(db_session, "backup", "failed", at=FINISHED)
    await _run(db_session, "purge", "queued", at=FINISHED)

    snapshot = await _reader(db_session).read()

    assert snapshot.job_runs == (
        JobRunCount(job="backup", status="failed", count=1),
        JobRunCount(job="backup", status="succeeded", count=2),
        JobRunCount(job="purge", status="queued", count=1),
    )
    assert snapshot.job_last_success == (JobSuccess(job="backup", at=FINISHED),)


async def test_the_totals_and_sizes_are_plain_numbers(db_session: AsyncSession) -> None:
    """A fresh database has no items, accounts or media, but has a size."""
    snapshot = await _reader(db_session).read()

    assert (snapshot.items, snapshot.users, snapshot.media_bytes) == (0, 0, 0)
    assert snapshot.database_bytes > 0
    assert snapshot.worker_last_heartbeat is None
    assert snapshot.sign_in_locks.accounts == 0


async def test_the_worker_heartbeat_is_the_latest_report(
    db_session: AsyncSession,
) -> None:
    """Any worker reporting in counts, and the newest wins."""
    for worker, at in (("a", FINISHED), ("b", FINISHED.replace(hour=5))):
        await db_session.execute(
            text("INSERT INTO worker_heartbeats VALUES (:w, :at)"),
            {"w": worker, "at": at},
        )

    snapshot = await _reader(db_session).read()

    assert snapshot.worker_last_heartbeat == FINISHED.replace(hour=5)


async def test_free_space_is_read_for_each_directory_that_exists(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """A missing directory is left out rather than failing the scrape."""
    snapshot = await _reader(
        db_session, {"media": tmp_path, "gone": tmp_path / "nowhere"}
    ).read()

    assert [s.area for s in snapshot.storage_free] == ["media"]
    assert isinstance(snapshot.storage_free[0], StorageFree)
    assert snapshot.storage_free[0].free_bytes > 0
