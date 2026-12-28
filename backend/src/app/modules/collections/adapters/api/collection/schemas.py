import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field

from app.modules.collections.application.add_items_to_collection import (
    MAX_ITEMS_PER_REQUEST,
)
from app.modules.collections.application.create_collection import (
    CreateCollectionCommand,
)
from app.modules.collections.application.definition_limits import (
    ensure_definition_within_limits,
)
from app.modules.collections.application.update_collection import (
    UpdateCollectionCommand,
)
from app.modules.collections.domain.collection import MAX_NAME_LENGTH, CollectionKind
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
    CollectionHistoryEntry,
)
from app.modules.collections.domain.errors import InvalidDefinitionError
from app.platform.request_model import RequestModel
from app.shared_kernel.slug_rules import MAX_SLUG_LENGTH
from app.shared_kernel.undo import SkipReason

if TYPE_CHECKING:
    from app.modules.collections.application.get_collection import CollectionSummary
    from app.modules.collections.application.undo_collection_change import (
        CollectionUndoOutcome,
    )
    from app.modules.collections.domain.collection import Collection

_DEFINITION_EXAMPLE: dict[str, Any] = {
    "v": 1,
    "where": {
        "op": "and",
        "children": [
            {"kind": "type", "in": ["film"]},
            {"kind": "field", "type": "film", "key": "rating", "op": ">=", "value": 4},
        ],
    },
    "sort": [{"by": "name"}],
}
_DEFINITION_DESCRIPTION = (
    "A search query (as for `POST /node/search`) that makes this a smart "
    + "collection. Stored as sent once it validates."
)

_COLLECTION_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
    "name": "Weekend watchlist",
    "slug": "weekend-watchlist",
    "description": "Things to watch soon.",
    "kind": "manual",
    "visibility": "private",
    "definition": None,
    "favourite": False,
    "item_count": 3,
    "item_count_capped": False,
    "warnings": [],
    "created_at": "2026-08-23T10:14:44.465954Z",
    "updated_at": "2026-08-23T10:14:44.465954Z",
}


class CreateCollectionRequest(RequestModel):
    """Request body for creating a collection."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"name": "Weekend watchlist", "description": "Things to watch soon."},
                {"name": "Well rated films", "definition": _DEFINITION_EXAMPLE},
            ]
        }
    )

    name: str = Field(description="The collection's name.", max_length=MAX_NAME_LENGTH)
    description: str | None = Field(description="Free text about it.", default=None)
    slug: str | None = Field(
        default=None,
        max_length=MAX_SLUG_LENGTH,
        description="Derived from the name when omitted.",
    )
    definition: dict[str, Any] | None = Field(
        default=None, description=_DEFINITION_DESCRIPTION
    )
    kind: Literal[CollectionKind.CONNECTIONS] | None = Field(
        default=None,
        description=(
            "`connections` makes the `definition` a search over connections (as "
            + "for `POST /edges/search`) and the collection a list of them. "
            + "Omit it for a manual or item smart collection."
        ),
    )

    def to_command(self) -> CreateCollectionCommand:
        """Convert this request into a `CreateCollectionCommand`."""
        return CreateCollectionCommand(
            name=self.name,
            description=self.description,
            slug=self.slug,
            definition=self.definition,
            connections=self.kind is CollectionKind.CONNECTIONS,
        )


class UpdateCollectionRequest(RequestModel):
    """Request body for updating a collection.

    The kind is immutable. Omitted fields are left unchanged; a blank
    description clears it. Only a smart collection takes a `definition`.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"name": "Watchlist", "description": ""},
                {"slug": "watchlist"},
                {"favourite": True},
                {"name": "Weekend films", "regenerate_slug": True},
            ]
        }
    )

    name: str | None = Field(
        description="The collection's name.", default=None, max_length=MAX_NAME_LENGTH
    )
    description: str | None = Field(description="Free text about it.", default=None)
    definition: dict[str, Any] | None = Field(
        default=None, description="Replaces a smart collection's search query."
    )
    summary: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=10,
        description=(
            "Replaces the totals shown on the collection: up to 10 measures, each "
            + "`{fn, type, key}` or `{fn, origin}` as for `POST /nodes/aggregate`. "
            + "An empty list shows none. Cannot be combined with `reset_summary`."
        ),
    )
    reset_summary: bool = Field(
        default=False,
        description=(
            "Go back to the automatic totals. Cannot be combined with `summary`."
        ),
    )
    favourite: bool | None = Field(
        default=None,
        description=(
            "Mark it as a favourite of yours, or take the mark off. Only yours "
            + "changes; the collection and its last-changed time are left alone."
        ),
    )
    slug: str | None = Field(
        default=None,
        max_length=MAX_SLUG_LENGTH,
        description=(
            "A new slug, normalised. Must be unused among your collections and "
            + "must not look like an id. The old slug stops working."
        ),
    )
    regenerate_slug: bool = Field(
        default=False,
        description=(
            "Rebuild the slug from the collection's name. Cannot be combined "
            + "with `slug`."
        ),
    )

    def to_command(self, collection_id: uuid.UUID) -> UpdateCollectionCommand:
        """Convert this request into an `UpdateCollectionCommand`."""
        return UpdateCollectionCommand(
            collection_id=collection_id,
            name=self.name,
            description=self.description,
            definition=self.definition,
            slug=self.slug,
            regenerate_slug=self.regenerate_slug,
            summary=self.summary,
            reset_summary=self.reset_summary,
            favourite=self.favourite,
        )


class AddItemsRequest(RequestModel):
    """Request body for putting items on a collection."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"item_ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30"]}]
        }
    )

    item_ids: list[uuid.UUID] = Field(
        description="The items to put on the collection.",
        max_length=MAX_ITEMS_PER_REQUEST,
    )


class RemoveItemsRequest(RequestModel):
    """Request body for taking items off a collection."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"item_ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30"]}]
        }
    )

    item_ids: list[uuid.UUID] = Field(
        description="The items to take off the collection.",
        max_length=MAX_ITEMS_PER_REQUEST,
    )


class AddItemsResponse(BaseModel):
    """Outcome of adding items to a collection."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"added": 2}]})

    added: int = Field(description="How many items were not already on it.")


class CollectionCountResponse(BaseModel):
    """The exact number of items on a collection."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"count": 1234}]})

    count: int = Field(description="Live items on it, with no cap.")


class DefinitionWarningResponse(BaseModel):
    """A part of a smart collection's definition that no longer applies."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "path": "where.children[1]",
                    "message": "The field 'rating' of 'film' no longer exists.",
                }
            ]
        }
    )

    path: str = Field(description="JSON path of the condition in the definition.")
    message: str = Field(description="Why it no longer applies.")


class CollectionListEntry(BaseModel):
    """A collection in a list: as `CollectionResponse`, but maybe not counted."""

    model_config = ConfigDict(json_schema_extra={"examples": [_COLLECTION_EXAMPLE]})

    id: uuid.UUID = Field(description="The collection's id.")
    name: str = Field(description="Its name.")
    slug: str = Field(description="Its short name for links, unique among yours.")
    description: str | None = Field(description="Free text about it.", default=None)
    kind: CollectionKind
    visibility: str = Field(description="Who can see it; only `private` for now.")
    definition: dict[str, Any] | None = Field(
        default=None, description="A smart collection's search query; null if manual."
    )
    summary: list[dict[str, Any]] | None = Field(
        default=None,
        description=(
            "The totals the person chose to show, as measures for "
            + "`POST /nodes/aggregate`; null means the automatic ones."
        ),
    )
    favourite: bool = Field(
        default=False, description="Whether you have marked it as a favourite."
    )
    item_count: int | None = Field(
        description=(
            "Live items on it; for a smart collection, capped at 1000. Null when "
            + "the list was asked not to count (`counts=false`)."
        )
    )
    item_count_capped: bool = Field(
        default=False, description="True when the real count is above `item_count`."
    )
    warnings: list[DefinitionWarningResponse] = Field(
        description=(
            "Conditions that no longer apply; filled for a single smart collection, "
            + "empty in lists."
        ),
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, summary: CollectionSummary) -> Self:
        """Build a response from a collection summary."""
        collection = summary.collection
        definition = collection.definition
        warnings = [
            DefinitionWarningResponse(path=w.path, message=w.message)
            for w in summary.warnings
        ]
        if definition is not None:
            try:
                ensure_definition_within_limits(definition)
            except InvalidDefinitionError:
                # Stored before the limits existed: never fail the response on it.
                definition = None
                warnings.append(
                    DefinitionWarningResponse(
                        path="", message="The saved conditions cannot be shown."
                    )
                )
        return cls(
            id=collection.id,
            name=collection.name,
            slug=str(collection.slug),
            description=collection.description,
            kind=collection.kind,
            visibility=str(collection.visibility),
            definition=definition,
            summary=collection.summary,
            favourite=collection.favourite,
            item_count=summary.item_count,
            item_count_capped=summary.item_count_capped,
            warnings=warnings,
            created_at=collection.created_at,
            updated_at=collection.updated_at,
        )


class CollectionResponse(CollectionListEntry):
    """A collection as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_COLLECTION_EXAMPLE]})

    item_count: int = Field(  # a single collection is always counted
        description="Live items on it; for a smart collection, capped at 1000."
    )


class DeletedCollectionResponse(BaseModel):
    """A deleted collection as listed in Recently deleted."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
                    "name": "Weekend watchlist",
                    "kind": "manual",
                    "deleted_at": "2026-10-25T09:30:12.104233Z",
                },
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21",
                    "name": "Highly rated films",
                    "kind": "dynamic",
                    "deleted_at": "2026-10-24T18:02:47.551920Z",
                },
            ]
        }
    )

    id: uuid.UUID = Field(description="The collection's id.")
    name: str = Field(description="Its name.")
    kind: CollectionKind
    deleted_at: datetime = Field(description="When it was deleted.")

    @classmethod
    def from_domain(cls, collection: Collection) -> DeletedCollectionResponse:
        """Build a response from a deleted domain `Collection`."""
        # The repository only lists deleted rows, so the mark is always set.
        return cls(
            id=collection.id,
            name=collection.name,
            kind=collection.kind,
            deleted_at=cast("datetime", collection.deleted_at),
        )


COLLECTION_HISTORY_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21",
    "action": "updated",
    "actor_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e01",
    "via_token": False,
    "cause": "edit",
    "run_id": None,
    "changes": {"name": {"old": "Watchlist", "new": "Weekend watchlist"}},
    "undoes": None,
    "created_at": "2026-12-23T10:00:00Z",
}


class CollectionHistoryEntryResponse(BaseModel):
    """One recorded change to a collection."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [COLLECTION_HISTORY_EXAMPLE]}
    )

    id: uuid.UUID = Field(description="The entry's id.")
    action: CollectionAction = Field(
        description="What happened: created, updated, deleted, restored, or items "
        + "added or removed."
    )
    actor_id: uuid.UUID = Field(description="Who made the change.")
    via_token: bool = Field(description="Whether it was made with an access token.")
    cause: CollectionCause = Field(
        description="Why: an edit, an import, a bulk action or the system."
    )
    run_id: uuid.UUID | None = Field(
        default=None,
        description="Shared by the entries of one bulk action or import; else null.",
    )
    changes: dict[str, dict[str, Any]] = Field(
        description="Each changed value with what it was (`old`) and became (`new`); "
        + "a missing `old` means added and a missing `new` removed. Items joining or "
        + "leaving give a `count` and the first of their `item_ids`."
    )
    undoes: uuid.UUID | None = Field(
        default=None,
        description="For an undo, the entry whose changes it put back; else null.",
    )
    created_at: datetime = Field(description="When it happened.")

    @classmethod
    def from_domain(
        cls, entry: CollectionHistoryEntry
    ) -> CollectionHistoryEntryResponse:
        """Build from a recorded entry."""
        return cls(
            id=entry.id,
            action=entry.action,
            actor_id=entry.actor_id,
            via_token=entry.via_token,
            cause=entry.cause,
            run_id=entry.run_id,
            changes=entry.changes,
            undoes=entry.undoes,
            created_at=entry.at,
        )


class CollectionUndoRequest(RequestModel):
    """Which of an entry's changes to put back."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"fields": ["name"]}]})

    fields: list[str] | None = Field(
        default=None,
        max_length=200,
        description="Only these changed fields (as the entry names them); every "
        + "change that still stands when omitted.",
    )


class CollectionUndoSkipped(BaseModel):
    """A change left alone, and why."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"field": "name", "reason": "changed_since"}]}
    )

    field: str = Field(description="The changed field, as the entry names it.")
    reason: SkipReason = Field(
        description="`changed_since`: it has changed again. `not_undoable`: it "
        + "cannot be set back. `not_allowed`: putting it back was refused."
    )


class CollectionUndoResponse(BaseModel):
    """What an undo put back and what it left alone."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "entry_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31",
                    "collection_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
                    "restored": ["description"],
                    "skipped": [{"field": "name", "reason": "changed_since"}],
                }
            ]
        }
    )

    entry_id: uuid.UUID = Field(description="The entry that was undone.")
    collection_id: uuid.UUID = Field(description="The collection it changed.")
    restored: list[str] = Field(description="The fields put back.")
    skipped: list[CollectionUndoSkipped] = Field(description="The fields left alone.")

    @classmethod
    def from_domain(cls, outcome: CollectionUndoOutcome) -> CollectionUndoResponse:
        """Build from the outcome of an undo."""
        return cls(
            entry_id=outcome.entry_id,
            collection_id=outcome.collection_id,
            restored=list(outcome.restored),
            skipped=[
                CollectionUndoSkipped(field=s.field, reason=s.reason)
                for s in outcome.skipped
            ],
        )
