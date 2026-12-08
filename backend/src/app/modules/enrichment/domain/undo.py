"""What puts an item back after an apply: the values it had, and its link as it was."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.modules.enrichment.domain.review import (
    ItemChanges,
    ItemSnapshot,
    own_definitions,
)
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
        own_schema=own_definitions(item) if applied.new_fields else None,
    )


@dataclass(frozen=True, kw_only=True)
class LinkState:
    """An item's link to a record as it stood before an apply."""

    kind: str
    external_id: str
    fields: dict[str, str]
    fetched_at: datetime
    identifiers: tuple[str, ...] = ()
    image: str | None = None
    given: dict[str, list[str]] = field(default_factory=dict)
    own_mapping: dict[str, str] = field(default_factory=dict)
    targets: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class LinkUndo:
    """One source's link before an apply; `before` is `None` if the apply made it."""

    provider: str
    before: LinkState | None

    def to_json(self) -> dict[str, JsonValue]:
        """Return the link as plain JSON."""
        state = self.before
        return {
            "provider": self.provider,
            "before": None
            if state is None
            else {
                "kind": state.kind,
                "external_id": state.external_id,
                "fields": dict(state.fields),
                "fetched_at": state.fetched_at.isoformat(),
                "identifiers": list(state.identifiers),
                "image": state.image,
                "given": {k: list[JsonValue](v) for k, v in state.given.items()},
                "own_mapping": dict(state.own_mapping),
                "targets": dict(state.targets),
            },
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LinkUndo:
        """Read a link back from what `to_json` wrote."""
        state = data["before"]
        return cls(
            provider=data["provider"],
            before=None
            if state is None
            else LinkState(
                kind=state["kind"],
                external_id=state["external_id"],
                fields=dict(state["fields"]),
                fetched_at=datetime.fromisoformat(state["fetched_at"]),
                identifiers=tuple(state["identifiers"]),
                # An undo kept before pictures were remembered has none.
                image=state.get("image"),
                given={k: list(v) for k, v in state["given"].items()},
                own_mapping=dict(state["own_mapping"]),
                targets=dict(state["targets"]),
            ),
        )


@dataclass(frozen=True, kw_only=True)
class UndoRecord:
    """Everything needed to undo one apply, kept for a short while.

    `version` is the item's version the apply produced: the undo is only allowed
    while the item is still at it. `links` is each link the apply touched, and `files`
    the pictures it kept.
    """

    owner_id: uuid.UUID
    item_id: uuid.UUID
    version: datetime
    changes: ItemChanges
    links: tuple[LinkUndo, ...]
    # Files the apply attached, which an undo deletes.
    files: tuple[uuid.UUID, ...] = ()

    def to_json(self) -> dict[str, JsonValue]:
        """Return the record as plain JSON, for the short-lived store."""
        tags: list[JsonValue] | None = (
            None if self.changes.tags is None else list[JsonValue](self.changes.tags)
        )
        return {
            "owner_id": str(self.owner_id),
            "item_id": str(self.item_id),
            "version": self.version.isoformat(),
            "changes": {
                "name": self.changes.name,
                "description": self.changes.description,
                "tags": tags,
                "attributes": self.changes.attributes,
                "own_schema": self.changes.own_schema,
            },
            "links": [link.to_json() for link in self.links],
            "files": [str(file_id) for file_id in self.files],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> UndoRecord:
        """Read a record back from what `to_json` wrote."""
        changes = data["changes"]
        return cls(
            owner_id=uuid.UUID(data["owner_id"]),
            item_id=uuid.UUID(data["item_id"]),
            version=datetime.fromisoformat(data["version"]),
            changes=ItemChanges(
                name=changes["name"],
                description=changes["description"],
                tags=changes["tags"],
                attributes=changes["attributes"],
                own_schema=changes["own_schema"],
            ),
            links=tuple(LinkUndo.from_json(link) for link in data["links"]),
            # An undo kept before pictures could be applied has none.
            files=tuple(uuid.UUID(file_id) for file_id in data.get("files", [])),
        )
