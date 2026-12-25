"""Writing a change to a collection into its history, with the change."""

from typing import TYPE_CHECKING

from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
    CollectionChange,
    collection_values,
)
from app.shared_kernel.changes import changes_between

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.modules.collections.domain.collection import Collection
    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.changes import Changes


async def record_collection(
    repos: CollectionsRepos,
    actor: Actor,
    collection: Collection,
    action: CollectionAction,
    changes: Changes,
    *,
    at: datetime | None = None,
    run_id: uuid.UUID | None = None,
    cause: CollectionCause = CollectionCause.EDIT,
    undoes: uuid.UUID | None = None,
) -> None:
    """Add the entry in the same unit of work, where history is kept at all."""
    if repos.history is None:
        return
    await repos.history.record(
        CollectionChange(
            action=action,
            collection_id=collection.id,
            owner_id=collection.owner_id,
            changes=changes,
            at=at or collection.updated_at,
            run_id=run_id,
            cause=cause,
            undoes=undoes,
        ),
        actor,
    )


async def record_created(
    repos: CollectionsRepos,
    actor: Actor,
    collection: Collection,
    *,
    cause: CollectionCause = CollectionCause.EDIT,
    run_id: uuid.UUID | None = None,
) -> None:
    """Record a new collection with everything kept about it as new."""
    await record_collection(
        repos,
        actor,
        collection,
        CollectionAction.CREATED,
        changes_between({}, collection_values(collection)),
        cause=cause,
        run_id=run_id,
    )


async def purge_history(repos: CollectionsRepos, collection_id: uuid.UUID) -> None:
    """Forget a collection's entries along with the collection."""
    if repos.history is not None:
        await repos.history.purge(collection_id)
