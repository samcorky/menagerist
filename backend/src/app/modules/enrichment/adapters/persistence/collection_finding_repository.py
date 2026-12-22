import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select

from app.modules.enrichment.adapters.persistence.models import CollectionFindingModel
from app.modules.enrichment.domain.collection_finding import (
    CollectionFinding,
    CollectionFindingKind,
    MissingRecord,
)
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter


def _missing(record: MissingRecord) -> dict[str, Any]:
    return {
        "external_id": record.external_id,
        "title": record.title,
        "details": list(record.details),
        "image": record.image,
        "url": record.url,
    }


def _values(finding: CollectionFinding) -> dict[str, Any]:
    return {
        "owner_id": finding.owner_id,
        "kind": finding.kind.value,
        "provider": finding.provider,
        "hub_kind": finding.hub_kind,
        "hub_id": finding.hub_id,
        "hub_title": finding.hub_title,
        "group_label": finding.group_label,
        "work_kind": finding.work_kind,
        "have": finding.have,
        "total": finding.total,
        "at_least": finding.at_least,
        "missing": [_missing(record) for record in finding.missing],
        "owned_item_ids": [str(item) for item in finding.owned_item_ids],
        "dismissed_at": finding.dismissed_at,
        "item_id": finding.item_id,
        "created_at": finding.created_at,
        "updated_at": finding.updated_at,
    }


def _to_domain(model: CollectionFindingModel) -> CollectionFinding:
    return CollectionFinding(
        id=model.id,
        owner_id=model.owner_id,
        created_at=model.created_at,
        updated_at=model.updated_at,
        kind=CollectionFindingKind(model.kind),
        provider=model.provider,
        hub_kind=model.hub_kind,
        hub_id=model.hub_id,
        hub_title=model.hub_title,
        group_label=model.group_label,
        work_kind=model.work_kind,
        have=model.have,
        total=model.total,
        at_least=model.at_least,
        missing=tuple(
            MissingRecord(
                external_id=r["external_id"],
                title=r["title"],
                details=tuple(r["details"]),
                image=r["image"],
                url=r["url"],
            )
            for r in model.missing
        ),
        owned_item_ids=tuple(uuid.UUID(item) for item in model.owned_item_ids),
        dismissed_at=model.dismissed_at,
        item_id=model.item_id,
    )


class SqlAlchemyCollectionFindingRepository:
    """Postgres-backed `CollectionFindingRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, finding: CollectionFinding) -> None:
        """Keep a new finding."""
        self._session.add(CollectionFindingModel(id=finding.id, **_values(finding)))

    async def save(self, finding: CollectionFinding) -> None:
        """Store a changed finding."""
        model = await self._session.get(CollectionFindingModel, finding.id)
        if model is not None:
            for name, value in _values(finding).items():
                setattr(model, name, value)

    async def remove(self, finding: CollectionFinding) -> None:
        """Delete a finding."""
        await self._session.execute(
            delete(CollectionFindingModel).where(
                CollectionFindingModel.id == finding.id
            )
        )

    async def get(
        self, finding_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionFinding | None:
        """Return one finding, or `None`."""
        statement = select(CollectionFindingModel).where(
            CollectionFindingModel.id == finding_id,
            owned_by(CollectionFindingModel, scope.user_id),
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def get_by_key(
        self,
        provider: str,
        hub_kind: str,
        hub_id: str,
        work_kind: str,
        *,
        scope: ContentFilter,
    ) -> CollectionFinding | None:
        """Return the finding for one hub and kind of work, or `None`."""
        statement = select(CollectionFindingModel).where(
            CollectionFindingModel.provider == provider,
            CollectionFindingModel.hub_kind == hub_kind,
            CollectionFindingModel.hub_id == hub_id,
            CollectionFindingModel.work_kind == work_kind,
            owned_by(CollectionFindingModel, scope.user_id),
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_all(
        self, *, dismissed: bool, scope: ContentFilter
    ) -> list[CollectionFinding]:
        """Return the findings set aside or not, the most missing first."""
        away = CollectionFindingModel.dismissed_at.is_not(None)
        statement = (
            select(CollectionFindingModel)
            .where(
                away if dismissed else ~away,
                owned_by(CollectionFindingModel, scope.user_id),
            )
            .order_by(
                (CollectionFindingModel.total - CollectionFindingModel.have).desc(),
                CollectionFindingModel.have.desc(),
                CollectionFindingModel.id,
            )
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]
