"""Postgres storage for each process's counts."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.modules.system.adapters.persistence.models import ProcessMetricsModel
from app.modules.system.domain.metrics import ProcessSample, SampleKind

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession


def _to_json(sample: ProcessSample) -> dict[str, Any]:
    return {
        "family": sample.family,
        "kind": sample.kind.value,
        "help": sample.help,
        "name": sample.name,
        "labels": [list(pair) for pair in sample.labels],
        "value": sample.value,
    }


def _from_json(entry: dict[str, Any]) -> ProcessSample:
    return ProcessSample(
        family=entry["family"],
        kind=SampleKind(entry["kind"]),
        help=entry["help"],
        name=entry["name"],
        labels=tuple((str(key), str(value)) for key, value in entry["labels"]),
        value=float(entry["value"]),
    )


class SqlAlchemyProcessMetricsStore:
    """One row per process, its samples kept as JSON."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(
        self, process_id: str, samples: tuple[ProcessSample, ...], at: datetime
    ) -> None:
        """Upsert in one statement, so a process only ever has one row."""
        values = {"written_at": at, "samples": [_to_json(s) for s in samples]}
        statement = insert(ProcessMetricsModel).values(process_id=process_id, **values)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ProcessMetricsModel.process_id], set_=values
            )
        )

    async def get(self, process_id: str) -> tuple[ProcessSample, ...]:
        """The process's counts, locked until the transaction ends; none if absent.

        An absent process gets an empty row first, so there is always a row to lock
        and two callers adding to it wait for each other instead of one overwriting.
        """
        await self._session.execute(
            insert(ProcessMetricsModel)
            .values(process_id=process_id, written_at=func.now(), samples=[])
            .on_conflict_do_nothing(index_elements=[ProcessMetricsModel.process_id])
        )
        row = await self._session.scalar(
            select(ProcessMetricsModel.samples)
            .where(ProcessMetricsModel.process_id == process_id)
            .with_for_update()
        )
        return () if row is None else tuple(_from_json(entry) for entry in row)

    async def written_before(
        self, before: datetime, *, keep: str
    ) -> dict[str, tuple[ProcessSample, ...]]:
        """Stale processes other than `keep`, skipping any another caller holds."""
        rows = await self._session.execute(
            select(ProcessMetricsModel.process_id, ProcessMetricsModel.samples)
            .where(
                ProcessMetricsModel.written_at < before,
                ProcessMetricsModel.process_id != keep,
            )
            .order_by(ProcessMetricsModel.process_id)
            .with_for_update(skip_locked=True)
        )
        return {
            process_id: tuple(_from_json(entry) for entry in samples)
            for process_id, samples in rows
        }

    async def remove(self, process_ids: Collection[str]) -> None:
        """Delete these processes' rows."""
        if process_ids:
            await self._session.execute(
                delete(ProcessMetricsModel).where(
                    ProcessMetricsModel.process_id.in_(process_ids)
                )
            )

    async def written_since(
        self, since: datetime, *, also: str
    ) -> list[tuple[ProcessSample, ...]]:
        """Counts saved at or after `since`, and `also`'s, in process id order."""
        rows = await self._session.execute(
            select(ProcessMetricsModel.samples)
            .where(
                or_(
                    ProcessMetricsModel.written_at >= since,
                    ProcessMetricsModel.process_id == also,
                )
            )
            .order_by(ProcessMetricsModel.process_id)
        )
        return [tuple(_from_json(entry) for entry in row) for (row,) in rows]
