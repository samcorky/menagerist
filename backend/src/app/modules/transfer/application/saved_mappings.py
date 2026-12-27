"""Column mappings a person keeps by name, to read the same kind of CSV again."""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.domain.errors import SavedMappingNotFoundError
from app.modules.transfer.domain.saved_mapping import MappingSettings, SavedMapping
from app.modules.transfer.ports.unit_of_work import TransferRepos, TransferUnitOfWork
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler, QueryHandler
from app.shared_kernel.paging import Page, SearchedPagedQuery

if TYPE_CHECKING:
    from app.modules.transfer.ports.mapping_repository import SavedMappingRepository
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

# Whoever may import a CSV may keep the mappings that read one.
_ACCESS = Requires(TransferPermission.BUNDLE_IMPORT)


def _own(actor: Actor) -> ContentFilter:
    # A mapping is the person's own, as their uploads are, administrators included.
    return ContentFilter.of(actor.id)


async def _owned(
    mappings: SavedMappingRepository, mapping_id: uuid.UUID, actor: Actor
) -> SavedMapping:
    found = await mappings.get(mapping_id, scope=_own(actor))
    if found is None:
        raise SavedMappingNotFoundError(f"You have no saved mapping {mapping_id}.")
    return found


class SavedMappingSort(StrEnum):
    """What saved mappings can be sorted by: fields of the response."""

    NAME = "name"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"


@dataclass(kw_only=True)
class ListSavedMappingsQuery(SearchedPagedQuery[SavedMappingSort]):
    """A page of the person's saved mappings, optionally for one item type."""

    item_type: str | None = None


class ListSavedMappings(
    QueryHandler[TransferRepos, ListSavedMappingsQuery, Page[SavedMapping]]
):
    """List the person's saved mappings."""

    access: ClassVar[Access] = _ACCESS

    async def _handle(
        self, query: ListSavedMappingsQuery, actor: Actor
    ) -> Page[SavedMapping]:
        """Return a page of mappings after `query.after`."""
        return await self._repos.mappings.list(
            scope=_own(actor),
            page=query.page_request(),
            q=query.q,
            item_type=query.item_type,
        )


@dataclass(frozen=True, kw_only=True)
class SavedMappingQuery:
    """One of the person's saved mappings."""

    mapping_id: uuid.UUID


class GetSavedMapping(QueryHandler[TransferRepos, SavedMappingQuery, SavedMapping]):
    """Return one of the person's saved mappings.

    Raises:
        SavedMappingNotFoundError: the person has no such mapping.
    """

    access: ClassVar[Access] = _ACCESS

    async def _handle(self, query: SavedMappingQuery, actor: Actor) -> SavedMapping:
        """Read the mapping."""
        return await _owned(self._repos.mappings, query.mapping_id, actor)


@dataclass(frozen=True, kw_only=True)
class CreateSavedMappingCommand:
    """Keep a mapping for files of `item_type` under `name`."""

    name: str
    item_type: str
    settings: MappingSettings


class CreateSavedMapping(
    CommandHandler[TransferUnitOfWork, CreateSavedMappingCommand, SavedMapping]
):
    """Save a new mapping for the person.

    Raises:
        InvalidSavedMappingError: the name or the columns cannot be kept.
        ConflictError: the person has a mapping of that name for the type.
    """

    access: ClassVar[Access] = _ACCESS

    async def _handle(
        self, command: CreateSavedMappingCommand, actor: Actor
    ) -> SavedMapping:
        """Create the mapping and commit it."""
        mapping = SavedMapping.create(
            owner_id=actor.id,
            name=command.name,
            item_type=command.item_type,
            settings=command.settings,
        )
        async with self._uow as repos:
            await repos.mappings.add(mapping)
            await self._uow.commit()
        logger.info("saved mapping created", mapping_id=mapping.id)
        return mapping


@dataclass(frozen=True, kw_only=True)
class UpdateSavedMappingCommand:
    """Rename a mapping or keep new settings in it; `None` leaves one alone."""

    mapping_id: uuid.UUID
    name: str | None = None
    settings: MappingSettings | None = None


class UpdateSavedMapping(
    CommandHandler[TransferUnitOfWork, UpdateSavedMappingCommand, SavedMapping]
):
    """Change one of the person's saved mappings.

    Raises:
        SavedMappingNotFoundError: the person has no such mapping.
        InvalidSavedMappingError: the name or the columns cannot be kept.
        ConflictError: another of the person's mappings for the type has the name.
    """

    access: ClassVar[Access] = _ACCESS

    async def _handle(
        self, command: UpdateSavedMappingCommand, actor: Actor
    ) -> SavedMapping:
        """Apply the changes and commit."""
        async with self._uow as repos:
            mapping = await _owned(repos.mappings, command.mapping_id, actor)
            if command.name is not None:
                mapping.rename(command.name)
            if command.settings is not None:
                mapping.replace_settings(command.settings)
            await repos.mappings.save(mapping)
            await self._uow.commit()
        logger.info("saved mapping updated", mapping_id=mapping.id)
        return mapping


class DeleteSavedMapping(CommandHandler[TransferUnitOfWork, SavedMappingQuery, None]):
    """Delete one of the person's saved mappings. Imports made with it are untouched.

    Raises:
        SavedMappingNotFoundError: the person has no such mapping.
    """

    access: ClassVar[Access] = _ACCESS

    async def _handle(self, command: SavedMappingQuery, actor: Actor) -> None:
        """Delete the mapping and commit."""
        async with self._uow as repos:
            mapping = await _owned(repos.mappings, command.mapping_id, actor)
            await repos.mappings.delete(mapping.id)
            await self._uow.commit()
        logger.info("saved mapping deleted", mapping_id=command.mapping_id)
