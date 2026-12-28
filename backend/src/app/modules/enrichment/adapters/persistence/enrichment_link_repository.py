from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.modules.enrichment.adapters.persistence.models import EnrichmentLinkModel
from app.modules.enrichment.adapters.record_json import dump_record, load_record
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.platform.orm_mixins import owned_by
from app.shared_kernel.errors import ConflictError

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


def _to_domain(model: EnrichmentLinkModel) -> EnrichmentLink:
    return EnrichmentLink(
        id=model.id,
        owner_id=model.owner_id,
        item_id=model.item_id,
        provider=model.provider,
        kind=model.kind,
        external_id=model.external_id,
        fields=dict(model.fields),
        fetched_at=model.fetched_at,
        identifiers=tuple(model.identifiers),
        image=model.image,
        given=dict(model.given),
        own_mapping=dict(model.own_mapping),
        targets=dict(model.targets),
        kept=load_record(model.kept),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_model(link: EnrichmentLink) -> EnrichmentLinkModel:
    return EnrichmentLinkModel(
        id=link.id,
        owner_id=link.owner_id,
        item_id=link.item_id,
        provider=link.provider,
        kind=link.kind,
        external_id=link.external_id,
        fields=dict(link.fields),
        fetched_at=link.fetched_at,
        identifiers=list(link.identifiers),
        image=link.image,
        given=dict(link.given),
        own_mapping=dict(link.own_mapping),
        targets=dict(link.targets),
        kept=dump_record(link.kept) if link.kept is not None else None,
        kept_read_at=link.kept.read_at if link.kept is not None else None,
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


class SqlAlchemyEnrichmentLinkRepository:
    """Postgres-backed `EnrichmentLinkRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, link: EnrichmentLink) -> None:
        """Add a new link, refusing a second one for the same item and provider."""
        logger.debug("adding enrichment link", link_id=link.id)
        try:
            # A savepoint, so a refused insert does not roll back the caller's work.
            async with self._session.begin_nested():
                self._session.add(_to_model(link))
        except IntegrityError as exc:
            msg = "This item is already matched to a record from that source."
            raise ConflictError(msg) from exc

    async def save(self, link: EnrichmentLink) -> None:
        """Persist changes to an existing link."""
        logger.debug("saving enrichment link", link_id=link.id)
        await self._session.merge(_to_model(link))
        await self._session.flush()

    async def remove(self, link: EnrichmentLink) -> None:
        """Delete a link."""
        logger.debug("removing enrichment link", link_id=link.id)
        await self._session.execute(
            delete(EnrichmentLinkModel).where(EnrichmentLinkModel.id == link.id)
        )

    async def forget_kept_before(self, provider: str, before: datetime) -> int:
        """Forget records read before `before` on every link to `provider` at once."""
        result = await self._session.execute(
            update(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.provider == provider,
                EnrichmentLinkModel.kept_read_at < before,
            )
            .values(kept=None, kept_read_at=None)
        )
        return int(getattr(result, "rowcount", 0) or 0)

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every link of an item that is being hard-deleted."""
        logger.debug("purging enrichment links", item_id=item_id)
        await self._session.execute(
            delete(EnrichmentLinkModel).where(EnrichmentLinkModel.item_id == item_id)
        )

    async def get_for_item(
        self, item_id: uuid.UUID, provider: str, *, scope: ContentFilter
    ) -> EnrichmentLink | None:
        """Return the item link to `provider`, or `None`."""
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.item_id == item_id,
                EnrichmentLinkModel.provider == provider,
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.id)
            .limit(1)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_pictured(
        self, item_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[EnrichmentLink]]:
        """Return each item's links that offer a picture, ordered by provider."""
        if not item_ids:
            return {}
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.item_id.in_(list(item_ids)),
                EnrichmentLinkModel.image.is_not(None),
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.provider)
        )
        found: dict[uuid.UUID, list[EnrichmentLink]] = {}
        for model in (await self._session.execute(statement)).scalars():
            found.setdefault(model.item_id, []).append(_to_domain(model))
        return found

    async def list_linked_items(
        self, *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item with at least one link, once, by item id."""
        statement = (
            select(EnrichmentLinkModel.owner_id, EnrichmentLinkModel.item_id)
            .where(
                owned_by(EnrichmentLinkModel, scope.user_id),
                EnrichmentLinkModel.owner_id.is_not(None),
            )
            .distinct()
            .order_by(EnrichmentLinkModel.item_id)
        )
        return [
            (owner_id, item_id)
            for owner_id, item_id in (await self._session.execute(statement)).all()
            if owner_id is not None
        ]

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link the item has, ordered by provider."""
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.item_id == item_id,
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.provider)
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]

    async def list_for_records(
        self, provider: str, external_ids: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links to each of several records of one provider, in one read."""
        if not external_ids:
            return {}
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.provider == provider,
                EnrichmentLinkModel.external_id.in_(list(external_ids)),
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.id)
        )
        found: dict[str, list[EnrichmentLink]] = {}
        for model in (await self._session.execute(statement)).scalars():
            found.setdefault(model.external_id, []).append(_to_domain(model))
        return found

    async def list_for_identifiers(
        self, identifiers: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links sharing each of some identifiers, whatever their source."""
        wanted = list(dict.fromkeys(identifiers))
        if not wanted:
            return {}
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.identifiers.overlap(wanted),
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.id)
        )
        found: dict[str, list[EnrichmentLink]] = {}
        for model in (await self._session.execute(statement)).scalars():
            link = _to_domain(model)
            for shared in set(wanted) & set(link.identifiers):
                found.setdefault(shared, []).append(link)
        return found

    async def list_for_record(
        self, provider: str, external_id: str, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link to one record."""
        statement = (
            select(EnrichmentLinkModel)
            .where(
                EnrichmentLinkModel.provider == provider,
                EnrichmentLinkModel.external_id == external_id,
                owned_by(EnrichmentLinkModel, scope.user_id),
            )
            .order_by(EnrichmentLinkModel.id)
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]
