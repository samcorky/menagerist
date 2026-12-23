import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.collections.application.permissions import CollectionPermission
from app.modules.collections.application.record_collection_history import (
    record_collection,
)
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    membership_changes,
)
from app.modules.collections.domain.errors import CollectionNotFoundError
from app.modules.collections.ports.unit_of_work import CollectionsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RemoveItemFromCollectionCommand:
    """Request to take an item off a collection."""

    collection_id: uuid.UUID
    item_id: uuid.UUID


class RemoveItemFromCollection(
    CommandHandler[CollectionsUnitOfWork, RemoveItemFromCollectionCommand, None]
):
    """Take an item off a collection; removing an absent item is a no-op."""

    access: ClassVar[Access] = Content(CollectionPermission.COLLECTION_WRITE)

    async def _handle(
        self, command: RemoveItemFromCollectionCommand, actor: Actor
    ) -> None:
        """Remove the item, bump the collection's `updated_at` and commit.

        Raises:
            CollectionNotFoundError: If the collection is missing or deleted.
            CollectionKindError: If the collection is a smart collection.
        """
        async with self._uow as repos:
            collection = await repos.collections.get(
                command.collection_id, scope=self.scope(actor)
            )
            if collection is None:
                raise CollectionNotFoundError(
                    f"Collection {command.collection_id} not found"
                )
            self._guard.assert_can_modify(actor, collection.owner_id)
            collection.ensure_manual_membership()
            present = await repos.memberships.item_ids(
                collection.id, scope=self.scope(actor)
            )
            await repos.memberships.remove(collection.id, command.item_id)
            if command.item_id in present:
                collection.touch()
            await repos.collections.save(collection)
            if command.item_id in present:
                await record_collection(
                    repos,
                    actor,
                    collection,
                    CollectionAction.ITEMS_REMOVED,
                    membership_changes([command.item_id], added=False),
                )
            await self._uow.commit()
        logger.info(
            "item removed from collection",
            collection_id=collection.id,
            item_id=command.item_id,
        )
