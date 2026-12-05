"""The rows of a review: each source field against what the item holds."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.modules.enrichment.domain.conversion import TargetKind, convert
from app.modules.enrichment.domain.mapping import propose_target
from app.shared_kernel.three_way import FieldStatus, compare

_TICKED = frozenset({FieldStatus.NEW, FieldStatus.SOURCE_CHANGED})
_CORE_FIELDS = frozenset({"name", "description", "tags"})


@dataclass(frozen=True, kw_only=True)
class FieldInfo:
    """A field an enrichment can write to: the kind of value it holds, and its name.

    `own` marks a field this item alone has, not one of its type's.
    """

    kind: TargetKind
    label: str
    own: bool = False


@dataclass(frozen=True, kw_only=True)
class ItemSnapshot:
    """An item as a review reads it.

    `fields` are the fields a converted value can be written to, by key: the core
    ones (`name`, `description`, `tags`), then the type's and the item's own that hold
    a kind of value enrichment converts to. `version` is what a later write is checked
    against.
    """

    name: str
    description: str | None
    tags: list[str]
    attributes: dict[str, Any]
    version: datetime
    fields: Mapping[str, FieldInfo] = field(default_factory=dict)

    @property
    def own_fields(self) -> frozenset[str]:
        """The fields this item alone has."""
        return frozenset(key for key, info in self.fields.items() if info.own)

    def current(self, key: str) -> object:
        """Return what the item holds for the field `key`."""
        match key:
            case "name":
                return self.name
            case "description":
                return self.description
            case "tags":
                return self.tags
            case _:
                return self.attributes.get(key)


@dataclass(frozen=True, kw_only=True)
class ReviewRow:
    """One source field and where it would go.

    `target` is the item field it goes to (or `None` when it goes nowhere), and
    `converted` the value that would be written there, which is what the person
    sees. `status` is how it stands against the item, `None` without a target, and
    `options` are the item's fields that could take the value, for the person to pick.
    """

    source_field: str
    value: object
    target: str | None
    converted: object | None
    current: object | None
    status: FieldStatus | None
    ticked: bool
    options: tuple[str, ...]


def _status(
    target: str,
    converted: object,
    item: ItemSnapshot,
    last_applied: str | None,
) -> FieldStatus:
    current = item.current(target)
    if target == "tags" and isinstance(current, list) and isinstance(converted, list):
        # Tags are added to, never replaced: new ones are safe, ones held need nothing.
        return (
            FieldStatus.SAME
            if all(tag in current for tag in converted)
            else FieldStatus.NEW
        )
    return compare(current, last_applied, converted)


def build_rows(
    record: Mapping[str, object],
    mapping: Mapping[str, str],
    item: ItemSnapshot,
    hashes: Mapping[str, str],
) -> list[ReviewRow]:
    """Return a row for each field of `record`, in the source's order.

    A field goes where `mapping` (what was chosen for the item's type) says, else
    where it is proposed to go; a target the item no longer has, or one that cannot
    take the value, leaves the field unmapped. `hashes` are the digests kept at the
    last apply, by source field.
    """
    kinds = {key: info.kind for key, info in item.fields.items()}
    labels = {key: info.label for key, info in item.fields.items()}
    rows: list[ReviewRow] = []
    for source_field, value in record.items():
        options = tuple(
            key for key, kind in kinds.items() if convert(value, kind) is not None
        )
        chosen = mapping.get(source_field)
        target = (
            chosen
            if chosen in kinds
            else propose_target(source_field, value, kinds, labels)
        )
        converted = None if target is None else convert(value, kinds[target])
        if converted is None:
            rows.append(
                ReviewRow(
                    source_field=source_field,
                    value=value,
                    target=None,
                    converted=None,
                    current=None,
                    status=None,
                    ticked=False,
                    options=options,
                )
            )
            continue
        assert target is not None
        status = _status(target, converted, item, hashes.get(source_field))
        rows.append(
            ReviewRow(
                source_field=source_field,
                value=value,
                target=target,
                converted=converted,
                current=item.current(target),
                status=status,
                ticked=status in _TICKED,
                options=options,
            )
        )
    return rows


@dataclass(frozen=True, kw_only=True)
class ItemChanges:
    """What to write to an item: a field left `None` is unchanged.

    `tags` is the item's whole list once the new ones are added, and `attributes` its
    whole set of details once the new values are merged in.
    """

    name: str | None
    description: str | None
    tags: list[str] | None
    attributes: dict[str, Any] | None


def build_changes(item: ItemSnapshot, converted: Mapping[str, object]) -> ItemChanges:
    """Return the changes that writing `converted` (a value for each target) makes.

    A name and a description replace what the item has. Tags are added after the
    item's own, never repeating one. Any other target joins the item's details.
    """
    name = converted.get("name")
    description = converted.get("description")
    added = converted.get("tags")
    tags = (
        None
        if not isinstance(added, list)
        else [*item.tags, *dict.fromkeys(t for t in added if t not in item.tags)]
    )
    custom = {k: v for k, v in converted.items() if k not in _CORE_FIELDS}
    return ItemChanges(
        name=name if isinstance(name, str) else None,
        description=description if isinstance(description, str) else None,
        tags=tags,
        attributes={**item.attributes, **custom} if custom else None,
    )
