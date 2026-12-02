"""What puts an item back after an apply: the values it had, and its link as it was."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.modules.enrichment.domain.review import ItemChanges, ItemSnapshot
from app.shared_kernel.short_lived_store import JsonValue


def build_undo(item: ItemSnapshot, applied: ItemChanges) -> ItemChanges:
    """Return the changes that put `item` back, once `applied` has been written to it.

    Only what the apply changed is put back, and lists and details come back whole,
    exactly as they were. A description that was empty returns as the empty string,
    since the item update leaves a missing one unchanged.
    """
    return ItemChanges(
        name=None if applied.name is None else item.name,
        description=(None if applied.description is None else (item.description or "")),
        tags=None if applied.tags is None else list(item.tags),
        attributes=None if applied.attributes is None else dict(item.attributes),
    )


@dataclass(frozen=True, kw_only=True)
class LinkState:
    """An item's link to a record as it stood before an apply."""

    kind: str
    external_id: str
    fields: dict[str, str]
    fetched_at: datetime
    identifiers: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class UndoRecord:
    """Everything needed to undo one apply, kept for a short while.

    `version` is the item's version the apply produced: the undo is only allowed
    while the item is still at it. `link` is the link as it was, or `None` when the
    apply created it, so undoing removes it.
    """

    owner_id: uuid.UUID
    item_id: uuid.UUID
    provider: str
    version: datetime
    changes: ItemChanges
    link: LinkState | None

    def to_json(self) -> dict[str, JsonValue]:
        """Return the record as plain JSON, for the short-lived store."""
        link = self.link
        tags: list[JsonValue] | None = (
            None if self.changes.tags is None else list[JsonValue](self.changes.tags)
        )
        return {
            "owner_id": str(self.owner_id),
            "item_id": str(self.item_id),
            "provider": self.provider,
            "version": self.version.isoformat(),
            "changes": {
                "name": self.changes.name,
                "description": self.changes.description,
                "tags": tags,
                "attributes": self.changes.attributes,
            },
            "link": None
            if link is None
            else {
                "kind": link.kind,
                "external_id": link.external_id,
                "fields": dict(link.fields),
                "fetched_at": link.fetched_at.isoformat(),
                "identifiers": list(link.identifiers),
            },
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> UndoRecord:
        """Read a record back from what `to_json` wrote."""
        changes = data["changes"]
        link = data["link"]
        return cls(
            owner_id=uuid.UUID(data["owner_id"]),
            item_id=uuid.UUID(data["item_id"]),
            provider=data["provider"],
            version=datetime.fromisoformat(data["version"]),
            changes=ItemChanges(
                name=changes["name"],
                description=changes["description"],
                tags=changes["tags"],
                attributes=changes["attributes"],
            ),
            link=None
            if link is None
            else LinkState(
                kind=link["kind"],
                external_id=link["external_id"],
                fields=dict(link["fields"]),
                fetched_at=datetime.fromisoformat(link["fetched_at"]),
                # A record stored before identifiers were kept has none.
                identifiers=tuple(link.get("identifiers", ())),
            ),
        )
