"""What a change to a collection says, for the collection's history.

Only what the person set is kept: the name, description, slug, definition and totals.
Membership is kept as a count and the ids of the items, capped, never the items.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from app.shared_kernel.changes import Changes, changes_between

if TYPE_CHECKING:
    from app.modules.collections.domain.collection import Collection

# Enough to see what a change was without keeping a whole collection's ids.
MAX_ITEM_IDS_KEPT: Final = 100


class CollectionAction(StrEnum):
    """What happened to a collection."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    RESTORED = "restored"
    ITEMS_ADDED = "items_added"
    ITEMS_REMOVED = "items_removed"


class CollectionCause(StrEnum):
    """Why a change was made: who alone cannot say, as a bulk run acts as the person."""

    EDIT = "edit"
    ENRICHMENT = "enrichment"
    IMPORT = "import"
    BULK = "bulk"
    SYSTEM = "system"
    UNDO = "undo"


@dataclass(frozen=True, kw_only=True)
class CollectionChange:
    """One change to a collection, owned by the collection's owner."""

    action: CollectionAction
    collection_id: uuid.UUID
    owner_id: uuid.UUID
    changes: Changes
    at: datetime
    cause: CollectionCause = CollectionCause.EDIT
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class CollectionHistoryEntry:
    """One recorded change, as the collection's History card reads it."""

    id: uuid.UUID
    collection_id: uuid.UUID
    action: CollectionAction
    actor_id: uuid.UUID
    via_token: bool
    cause: CollectionCause
    run_id: uuid.UUID | None
    changes: Changes = field(default_factory=dict)
    at: datetime
    undoes: uuid.UUID | None = None


def collection_values(collection: Collection) -> dict[str, Any]:
    """A flat copy of what a history entry keeps of a collection."""
    return {
        "name": collection.name,
        "description": collection.description,
        "slug": collection.slug.value,
        "definition": collection.definition,
        "summary": collection.summary,
    }


def membership_changes(item_ids: list[uuid.UUID], *, added: bool) -> Changes:
    """The count of items that joined or left, and the first of their ids."""
    kept = [str(i) for i in item_ids[:MAX_ITEM_IDS_KEPT]]
    values = {"count": len(item_ids), "item_ids": kept}
    return changes_between({} if added else values, values if added else {})
