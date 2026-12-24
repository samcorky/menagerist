"""The record of changes to items and connections.

One entry per change, written in the same transaction as the change, so the history
cannot disagree with the data. What differs is worked out by `shared_kernel.changes`.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.shared_kernel.changes import Changes, snapshot
from app.shared_kernel.mixins import Identifiable, Owned

if TYPE_CHECKING:
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.node_type import NodeType
    from app.shared_kernel.actor import Actor


class SubjectKind(StrEnum):
    """What a history entry is about. Open to item types and other definitions."""

    ITEM = "item"
    CONNECTION = "connection"
    # A picture or file kept on an item or connection; the subject is its asset.
    MEDIA = "media"
    # An item type or a connection type, which concerns no item of its own.
    NODE_TYPE = "node_type"
    EDGE_TYPE = "edge_type"
    # A collection, which concerns no item of its own; its owner reads it.
    COLLECTION = "collection"
    # The instance settings an administrator saved, and one person's own settings.
    INSTANCE_SETTINGS = "instance_settings"
    USER_SETTINGS = "user_settings"
    # A saved field, field group or saved list.
    PRESET = "preset"
    # An item's match to a record at an outside source; its item reads it.
    ENRICHMENT_LINK = "enrichment_link"


class HistoryKind(StrEnum):
    """What happened."""

    ITEM_CREATED = "item.created"
    ITEM_UPDATED = "item.updated"
    ITEM_DELETED = "item.deleted"
    ITEM_RESTORED = "item.restored"
    CONNECTION_ADDED = "connection.added"
    CONNECTION_UPDATED = "connection.updated"
    CONNECTION_REMOVED = "connection.removed"
    MEDIA_ADDED = "media.added"
    MEDIA_UPDATED = "media.updated"
    MEDIA_REMOVED = "media.removed"
    TYPE_CREATED = "type.created"
    TYPE_UPDATED = "type.updated"
    TYPE_DELETED = "type.deleted"
    # The values of one field were removed from every item of the type.
    TYPE_PURGED = "type.purged"
    COLLECTION_CREATED = "collection.created"
    COLLECTION_UPDATED = "collection.updated"
    COLLECTION_DELETED = "collection.deleted"
    COLLECTION_RESTORED = "collection.restored"
    # Items joined or left a manual collection; the entry keeps their ids and count.
    COLLECTION_ITEMS_ADDED = "collection.items_added"
    COLLECTION_ITEMS_REMOVED = "collection.items_removed"
    SETTINGS_UPDATED = "settings.updated"
    SETTINGS_RESET = "settings.reset"
    PRESET_CREATED = "preset.created"
    PRESET_UPDATED = "preset.updated"
    PRESET_DELETED = "preset.deleted"
    LINK_ADDED = "link.added"
    LINK_UPDATED = "link.updated"
    LINK_REMOVED = "link.removed"


class ChangeCause(StrEnum):
    """Why it happened: who alone cannot say, as a bulk run acts as the person."""

    EDIT = "edit"
    ENRICHMENT = "enrichment"
    IMPORT = "import"
    BULK = "bulk"
    SYSTEM = "system"
    # Putting back what an earlier entry changed.
    UNDO = "undo"


@dataclass(kw_only=True, eq=False)
class HistoryEntry(Identifiable, Owned):
    """One change. It belongs to the owner of what changed, not to who changed it.

    `at` is the subject's own `updated_at` after the change, copied so the two match.
    """

    subject_kind: SubjectKind
    subject_id: uuid.UUID
    # The items concerned: the item itself, or both ends of a connection.
    item_ids: tuple[uuid.UUID, ...]
    kind: HistoryKind
    actor_id: uuid.UUID
    via_token: bool
    cause: ChangeCause
    run_id: uuid.UUID | None
    changes: Changes
    at: datetime
    # The entry this one puts back, when it is an undo.
    undoes: uuid.UUID | None = None
    # For a file: the item or connection it was on, which `item_ids` cannot name.
    target_id: uuid.UUID | None = None
    # The changes made together by one apply of an enrichment review, which can be
    # undone as one. Unlike `run_id` it does not make them news to the person.
    group_id: uuid.UUID | None = None

    @classmethod
    def for_item(
        cls,
        item: Node,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes | None = None,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about `item`."""
        entry = cls._about(
            SubjectKind.ITEM,
            item.id,
            item.owner_id,
            (item.id,),
            item.updated_at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )
        entry.group_id = group_id
        return entry

    @classmethod
    def for_connection(
        cls,
        edge: Edge,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes | None = None,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about a connection, which concerns the items at both ends."""
        return cls._about(
            SubjectKind.CONNECTION,
            edge.id,
            edge.owner_id,
            (edge.source_id, edge.target_id),
            edge.updated_at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )

    @classmethod
    def for_media(
        cls,
        asset_id: uuid.UUID,
        owner_id: uuid.UUID | None,
        item_ids: tuple[uuid.UUID, ...],
        kind: HistoryKind,
        actor: Actor,
        changes: Changes,
        at: datetime,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
        target_id: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about a file kept on the items `item_ids`."""
        entry = cls._about(
            SubjectKind.MEDIA,
            asset_id,
            owner_id,
            item_ids,
            at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )
        entry.target_id = target_id
        entry.group_id = group_id
        return entry

    @classmethod
    def for_link(
        cls,
        link_id: uuid.UUID,
        owner_id: uuid.UUID | None,
        item_id: uuid.UUID,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes,
        at: datetime,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about an item's match to a record at a source."""
        entry = cls._about(
            SubjectKind.ENRICHMENT_LINK,
            link_id,
            owner_id,
            (item_id,),
            at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )
        entry.group_id = group_id
        return entry

    @classmethod
    def for_type(
        cls,
        definition: NodeType | EdgeType,
        subject_kind: SubjectKind,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about an item type or connection type, which concerns no item."""
        return cls._about(
            subject_kind,
            definition.id,
            definition.owner_id,
            (),
            definition.updated_at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )

    @classmethod
    def for_subject(
        cls,
        subject_kind: SubjectKind,
        subject_id: uuid.UUID,
        owner_id: uuid.UUID | None,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes,
        at: datetime,
        *,
        cause: ChangeCause = ChangeCause.EDIT,
        run_id: uuid.UUID | None = None,
        undoes: uuid.UUID | None = None,
    ) -> HistoryEntry:
        """An entry about something another module keeps, which concerns no item."""
        return cls._about(
            subject_kind,
            subject_id,
            owner_id,
            (),
            at,
            kind,
            actor,
            changes,
            cause,
            run_id,
            undoes,
        )

    @classmethod
    def _about(
        cls,
        subject_kind: SubjectKind,
        subject_id: uuid.UUID,
        owner_id: uuid.UUID | None,
        item_ids: tuple[uuid.UUID, ...],
        at: datetime,
        kind: HistoryKind,
        actor: Actor,
        changes: Changes | None,
        cause: ChangeCause,
        run_id: uuid.UUID | None,
        undoes: uuid.UUID | None = None,
    ) -> HistoryEntry:
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            item_ids=item_ids,
            kind=kind,
            actor_id=actor.id,
            via_token=actor.grants is not None,
            cause=cause,
            run_id=run_id,
            changes=dict(changes or {}),
            at=at,
            undoes=undoes,
        )


def counts_as_own_edit(cause: ChangeCause, run_id: uuid.UUID | None) -> bool:
    """Whether a change is the person working on the item.

    Their own edits do, however many at once. An enrichment or an undo does when it is
    of one item, which they chose; a run over many does not, nor any bulk or system
    change.
    """
    return cause is ChangeCause.EDIT or (
        cause in (ChangeCause.ENRICHMENT, ChangeCause.UNDO) and run_id is None
    )


def is_news(cause: ChangeCause, run_id: uuid.UUID | None, *, via_token: bool) -> bool:
    """Whether a change is something the person did not do themselves.

    Their own edits are not news to them. A change made with an access token is: it
    was not made by hand, whatever its cause says.
    """
    return via_token or not counts_as_own_edit(cause, run_id)


@dataclass(frozen=True, kw_only=True)
class ChangeCount:
    """How many items one kind of change touched, for one cause."""

    kind: HistoryKind
    cause: ChangeCause
    via_token: bool
    items: int


def item_values(item: Node) -> dict[str, Any]:
    """A copy of what an item holds, one key per field."""
    return snapshot(
        {
            "name": item.name,
            "type": item.type,
            "description": item.description,
            "tags": item.tags,
            "extra_schema": item.extra_schema,
        },
        attributes=item.attributes,
    )


def connection_values(edge: Edge) -> dict[str, Any]:
    """A copy of what a connection holds: its type and its details."""
    return snapshot({"type": edge.type}, attributes=edge.attributes)


def _schema_values(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Each field a schema defines as `fields.<key>`, and which are required."""
    schema = schema or {}
    return {
        "required": list(schema.get("required") or []),
        **{
            f"fields.{key}": definition
            for key, definition in (schema.get("properties") or {}).items()
        },
    }


def node_type_values(item_type: NodeType) -> dict[str, Any]:
    """A copy of what an item type holds: how it looks, its settings and each field."""
    return snapshot(
        {
            "label": item_type.label,
            "description": item_type.description,
            "icon": item_type.icon,
            "colour": item_type.colour,
            "parent": item_type.parent,
            **_schema_values(item_type.attributes_schema),
        },
        settings=item_type.settings.to_stored(),
    )


def edge_type_values(connection_type: EdgeType) -> dict[str, Any]:
    """A copy of what a connection type holds: its wording, rules and each field."""
    return snapshot(
        {
            "slug": str(connection_type.slug),
            "label": connection_type.label,
            "reverse_label": connection_type.reverse_label,
            "description": connection_type.description,
            "directional": connection_type.directional,
            "holder": connection_type.holder,
            "source_types": list(connection_type.source_types),
            "target_types": list(connection_type.target_types),
            "parent": connection_type.parent,
            **_schema_values(connection_type.attributes_schema),
        }
    )
