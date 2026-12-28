from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.review import FieldInfo
from app.shared_kernel.errors import StaleVersionError

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.modules.enrichment.domain.review import ItemChanges, ItemSnapshot
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemFields:
    """Dict-backed `ItemFields` for tests: items are set up by hand."""

    def __init__(self) -> None:
        self._items: dict[uuid.UUID, tuple[uuid.UUID, ItemSnapshot]] = {}
        # Whether the actor may add choices to a type's fields.
        self.edits_types = True
        # The group each write named, in order, to see what an apply passed on.
        self.groups: list[uuid.UUID | None] = []
        # The run each write named, in order, to see what a run passed on.
        self.runs: list[uuid.UUID | None] = []

    def add(
        self, owner_id: uuid.UUID, item_id: uuid.UUID, snapshot: ItemSnapshot
    ) -> None:
        """Make `owner_id`'s item visible, as `snapshot`."""
        self._items[item_id] = (owner_id, snapshot)

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item, or `None` if unknown or not in `scope`."""
        found = self._items.get(item_id)
        return found[1] if found and scope.covers(found[0]) else None

    async def may_add_type_choices(self, actor: Actor) -> bool:
        """Answer as the test says."""
        return self.edits_types

    async def write(
        self,
        item_id: uuid.UUID,
        changes: ItemChanges,
        *,
        expected_version: datetime,
        actor: Actor,
        run_id: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> ItemSnapshot:
        """Write `changes`, if the item is the one that was read, and return it."""
        self.groups.append(group_id)
        self.runs.append(run_id)
        found = self._items.get(item_id)
        if found is None or found[0] != actor.id:
            raise ItemNotFoundError(f"Item {item_id} not found")
        owner_id, item = found
        if item.version != expected_version:
            raise StaleVersionError("This item has changed since you read it.")
        fields, own_schema = dict(item.fields), item.own_schema
        if changes.own_schema is not None:
            properties = dict(changes.own_schema["properties"])
            for added in changes.new_fields:
                properties[added.key] = {"title": added.label}
                fields[added.key] = FieldInfo(
                    kind=added.kind, label=added.label, own=True
                )
            own_schema = {**changes.own_schema, "properties": properties}
            gone = set((item.own_schema or {}).get("properties", {})) - set(properties)
            fields = {key: info for key, info in fields.items() if key not in gone}
        for choice in changes.new_choices:
            info = fields[choice.target]
            fields[choice.target] = replace(info, options=(*info.options, choice.value))
        updated = replace(
            item,
            fields=fields,
            own_schema=own_schema,
            name=item.name if changes.name is None else changes.name,
            description=(
                item.description if changes.description is None else changes.description
            ),
            tags=item.tags if changes.tags is None else list(changes.tags),
            attributes=(
                item.attributes
                if changes.attributes is None
                else dict(changes.attributes)
            ),
            version=item.version + timedelta(seconds=1),
        )
        self._items[item_id] = (owner_id, updated)
        return updated
