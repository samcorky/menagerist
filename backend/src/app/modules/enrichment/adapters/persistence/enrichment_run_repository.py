"""Runs in Postgres."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic_core import to_jsonable_python
from sqlalchemy import func, select

from app.modules.enrichment.adapters.persistence.models import EnrichmentRunModel
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    EnrichmentRunStatus,
    FillField,
    ItemResult,
    MadeLink,
    RunKind,
)
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter

_WAITING = (EnrichmentRunStatus.QUEUED.value, EnrichmentRunStatus.RUNNING.value)


class SqlAlchemyEnrichmentRunRepository:
    """Postgres-backed `EnrichmentRunRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, run: EnrichmentRun) -> None:
        """Keep a new run."""
        self._session.add(EnrichmentRunModel(**_values(run)))
        await self._session.flush()

    async def get(
        self, run_id: uuid.UUID, *, scope: ContentFilter, for_update: bool = False
    ) -> EnrichmentRun | None:
        """Return the run if in `scope`, locking its row when asked."""
        statement = (
            select(EnrichmentRunModel)
            .where(
                EnrichmentRunModel.id == run_id,
                owned_by(EnrichmentRunModel, scope.user_id),
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def save(self, run: EnrichmentRun) -> None:
        """Store a changed run."""
        await self._session.merge(EnrichmentRunModel(**_values(run)))
        await self._session.flush()

    async def list_for_owner(self, *, scope: ContentFilter) -> list[EnrichmentRun]:
        """Runs in `scope`, newest first."""
        statement = (
            select(EnrichmentRunModel)
            .where(owned_by(EnrichmentRunModel, scope.user_id))
            .order_by(EnrichmentRunModel.id.desc())
        )
        found = (await self._session.execute(statement)).scalars()
        return [_to_domain(model) for model in found]

    async def count_failed_since(self, since: datetime) -> int:
        """Runs that failed at or after `since`."""
        statement = select(func.count()).where(
            EnrichmentRunModel.status == EnrichmentRunStatus.FAILED.value,
            EnrichmentRunModel.finished_at >= since,
        )
        return (await self._session.execute(statement)).scalar_one()

    async def list_waiting(self) -> list[EnrichmentRun]:
        """Queued and running runs, the longest untouched first."""
        statement = (
            select(EnrichmentRunModel)
            .where(EnrichmentRunModel.status.in_(_WAITING))
            .order_by(EnrichmentRunModel.updated_at, EnrichmentRunModel.id)
        )
        found = (await self._session.execute(statement)).scalars()
        return [_to_domain(model) for model in found]


def _values(run: EnrichmentRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "owner_id": run.owner_id,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "kind": run.kind.value,
        "status": run.status.value,
        "item_ids": [str(item) for item in run.item_ids],
        "results": [_result(result) for result in run.results],
        "grants": None if run.grants is None else sorted(run.grants),
        "scheduled": run.scheduled,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "undone_at": run.undone_at,
        "failure": run.failure,
    }


def _result(result: ItemResult) -> dict[str, Any]:
    return {
        "item_id": str(result.item_id),
        "linked": [
            {
                "link_id": str(made.link_id),
                "provider": made.provider,
                "external_id": made.external_id,
                "title": made.title,
                "made_at": None if made.made_at is None else made.made_at.isoformat(),
                "because": made.because,
            }
            for made in result.linked
        ],
        "choose": list(result.choose),
        "failed": [list(pair) for pair in result.failed],
        "fill": [
            {"key": f.key, "title": f.title, "value": to_jsonable_python(f.value)}
            for f in result.fill
        ],
        "written": list(result.written),
        "reviewed": result.reviewed,
        "found": result.found,
        "differs": list(result.differs),
        "unlinked": result.unlinked,
    }


def _fill_field(stored: str | dict[str, Any]) -> FillField:
    # A run kept before fills had titles holds only the key.
    if isinstance(stored, str):
        return FillField(key=stored, title=stored, value=None)
    return FillField(key=stored["key"], title=stored["title"], value=stored["value"])


def _to_domain(model: EnrichmentRunModel) -> EnrichmentRun:
    return EnrichmentRun(
        id=model.id,
        owner_id=model.owner_id,
        created_at=model.created_at,
        updated_at=model.updated_at,
        kind=RunKind(model.kind),
        status=EnrichmentRunStatus(model.status),
        item_ids=tuple(uuid.UUID(item) for item in model.item_ids),
        results=tuple(
            ItemResult(
                item_id=uuid.UUID(r["item_id"]),
                linked=tuple(
                    MadeLink(
                        link_id=uuid.UUID(made["link_id"]),
                        provider=made["provider"],
                        external_id=made["external_id"],
                        title=made["title"],
                        # A run kept before links were timed has none.
                        made_at=(
                            datetime.fromisoformat(made["made_at"])
                            if made.get("made_at")
                            else None
                        ),
                        because=made.get("because", ""),
                    )
                    for made in r["linked"]
                ),
                choose=tuple(r["choose"]),
                failed=tuple((source, why) for source, why in r["failed"]),
                # A run kept before fills were found has neither.
                fill=tuple(_fill_field(f) for f in r.get("fill", ())),
                written=tuple(r.get("written", ())),
                reviewed=r["reviewed"],
                # A run kept before scans has none.
                found=r.get("found", 0),
                # A run kept before enrich runs has neither.
                differs=tuple(r.get("differs", ())),
                unlinked=r.get("unlinked", False),
            )
            for r in model.results
        ),
        grants=None if model.grants is None else frozenset(model.grants),
        scheduled=model.scheduled,
        started_at=model.started_at,
        finished_at=model.finished_at,
        undone_at=model.undone_at,
        failure=model.failure,
    )
