"""Take back a collection an import made, unless it has been changed since."""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.collections.application.permissions import CollectionPermission
from app.modules.collections.application.record_collection_history import (
    record_collection,
)
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
)
from app.modules.collections.ports.unit_of_work import CollectionsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class CreationUndone(StrEnum):
    """What became of the collection."""

    REMOVED = "removed"
    ALREADY_GONE = "already_gone"
    CHANGED_SINCE = "changed_since"


@dataclass(kw_only=True)
class UndoCollectionCreationCommand:
    """Request to take back the collection that `made_by_run` made."""

    collection_id: uuid.UUID
    made_by_run: uuid.UUID
    run_id: uuid.UUID
    undoes: uuid.UUID


class UndoCollectionCreation(
    CommandHandler[CollectionsUnitOfWork, UndoCollectionCreationCommand, CreationUndone]
):
    """Soft-delete a collection whose whole history is the run that made it.

    Any later entry, such as a new name or an item added, means the person has made
    it theirs, so it is left alone.
    """

    access: ClassVar[Access] = Content(CollectionPermission.COLLECTION_WRITE)

    async def _handle(
        self, command: UndoCollectionCreationCommand, actor: Actor
    ) -> CreationUndone:
        """Look at the newest entry, then delete in the same unit of work."""
        scope = self.scope(actor)
        async with self._uow as repos:
            collection = await repos.collections.get(command.collection_id, scope=scope)
            if collection is None:
                return CreationUndone.ALREADY_GONE
            self._guard.assert_can_delete(actor, collection.owner_id)
            newest = (
                None
                if repos.history is None
                else await repos.history.page(
                    collection.id,
                    scope=scope,
                    page=PageRequest(limit=1, sort="created_at", order=SortOrder.DESC),
                )
            )
            if (
                newest is None
                or not newest.items
                or newest.items[0].run_id != command.made_by_run
            ):
                return CreationUndone.CHANGED_SINCE
            collection.soft_delete()
            await repos.collections.save(collection)
            await record_collection(
                repos,
                actor,
                collection,
                CollectionAction.DELETED,
                {},
                cause=CollectionCause.UNDO,
                run_id=command.run_id,
                undoes=command.undoes,
            )
            await self._uow.commit()
        logger.info("imported collection removed", collection_id=collection.id)
        return CreationUndone.REMOVED
