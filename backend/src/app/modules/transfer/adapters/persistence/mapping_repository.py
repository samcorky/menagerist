from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.modules.transfer.adapters.persistence.import_repository import (
    settings_from_json,
    settings_to_json,
)
from app.modules.transfer.adapters.persistence.models import SavedMappingModel
from app.modules.transfer.domain.saved_mapping import SavedMapping
from app.platform.keyset import keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import owned_by
from app.platform.text_search import contains_any
from app.shared_kernel.errors import ConflictError

if TYPE_CHECKING:
    import builtins
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest

logger = structlog.get_logger()

# What `list` can sort by; the names are fields of the API's mapping response.
_SORT_COLUMNS = {
    "name": text_column(SavedMappingModel.name),
    "created_at": timestamp_column(SavedMappingModel.created_at),
    "updated_at": timestamp_column(SavedMappingModel.updated_at),
}


def _to_domain(model: SavedMappingModel) -> SavedMapping:
    """Convert an ORM row into the domain entity."""
    return SavedMapping(
        id=model.id,
        owner_id=model.owner_id,
        name=model.name,
        item_type=model.item_type,
        settings=settings_from_json(model.settings),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_model(mapping: SavedMapping) -> SavedMappingModel:
    """Convert a domain entity into its ORM row."""
    return SavedMappingModel(
        id=mapping.id,
        owner_id=mapping.owner_id,
        name=mapping.name,
        item_type=mapping.item_type,
        settings=settings_to_json(mapping.settings),
        created_at=mapping.created_at,
        updated_at=mapping.updated_at,
    )


class SqlAlchemySavedMappingRepository:
    """Postgres-backed `SavedMappingRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, mapping: SavedMapping) -> None:
        """Add a new mapping; `ConflictError` if the name is taken for the type."""
        logger.debug("adding saved mapping", mapping_id=mapping.id)
        await self._write(mapping)

    async def save(self, mapping: SavedMapping) -> None:
        """Persist changes; `ConflictError` if the name is taken for the type."""
        logger.debug("saving saved mapping", mapping_id=mapping.id)
        await self._write(mapping)

    async def _write(self, mapping: SavedMapping) -> None:
        try:
            # A savepoint keeps the session usable after a rejected write.
            async with self._session.begin_nested():
                await self._session.merge(_to_model(mapping))
                await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(_taken(mapping)) from exc

    async def delete(self, mapping_id: uuid.UUID) -> None:
        """Remove a mapping; nothing happens if there is none."""
        await self._session.execute(
            delete(SavedMappingModel).where(SavedMappingModel.id == mapping_id)
        )
        await self._session.flush()

    async def get(
        self, mapping_id: uuid.UUID, *, scope: ContentFilter
    ) -> SavedMapping | None:
        """Return the mapping with `mapping_id` within `scope`, or `None`."""
        stmt = (
            select(SavedMappingModel)
            .where(
                SavedMappingModel.id == mapping_id,
                owned_by(SavedMappingModel, scope.user_id),
            )
            # A read session may outlive a commit made through another session.
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def every(
        self, *, scope: ContentFilter, item_type: str | None = None
    ) -> builtins.list[SavedMapping]:
        """Every mapping in `scope`, or only `item_type`'s, by id."""
        stmt = (
            select(SavedMappingModel)
            .where(owned_by(SavedMappingModel, scope.user_id))
            .order_by(SavedMappingModel.id)
        )
        if item_type is not None:
            stmt = stmt.where(SavedMappingModel.item_type == item_type)
        return [_to_domain(m) for m in (await self._session.execute(stmt)).scalars()]

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        item_type: str | None = None,
    ) -> Page[SavedMapping]:
        """Return one page of the mappings in `scope`, in the order `page` asks."""
        stmt = select(SavedMappingModel).where(
            owned_by(SavedMappingModel, scope.user_id)
        )
        if item_type is not None:
            stmt = stmt.where(SavedMappingModel.item_type == item_type)
        match = contains_any(q, close=(SavedMappingModel.name,))
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=SavedMappingModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )


def _taken(mapping: SavedMapping) -> str:
    return f"You already have a mapping called '{mapping.name}' for this item type."
