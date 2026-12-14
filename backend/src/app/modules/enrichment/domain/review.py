"""The rows of a review: each source field against what the item holds."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.modules.enrichment.domain.conversion import (
    CHOICE_KINDS,
    TargetKind,
    convert,
    fits,
)
from app.modules.enrichment.domain.mapping import propose_target, same_name
from app.modules.enrichment.domain.new_choices import MAX_CHOICE_LENGTH, NewChoice
from app.modules.enrichment.domain.new_fields import (
    MAX_LABEL_LENGTH,
    NewField,
    suggested_kinds,
)
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.field_names import plain
from app.shared_kernel.field_shapes import is_usable_key
from app.shared_kernel.text import fold
from app.shared_kernel.three_way import FieldStatus, compare

_TICKED = frozenset({FieldStatus.NEW, FieldStatus.SOURCE_CHANGED})
_CORE_FIELDS = frozenset({"name", "description", "tags"})


@dataclass(frozen=True, kw_only=True)
class FieldInfo:
    """A field an enrichment can write to: the kind of value it holds, and its name.

    `own` marks a field this item alone has, not one of its type's, and `new` one
    that is only proposed: applying a value to it adds it.
    """

    kind: TargetKind
    label: str
    own: bool = False
    new: bool = False
    # What a choice field offers.
    options: tuple[str, ...] = ()
    # Whether a review may add to those: not for a field using a saved list.
    addable: bool = False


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
    # Keys the item uses for something enrichment cannot write, so not in `fields`.
    reserved: frozenset[str] = frozenset()
    # The definitions of the item's own fields, as stored.
    own_schema: Mapping[str, Any] | None = None
    # Choices counted among their fields' that are not stored yet.
    added_choices: tuple[NewChoice, ...] = ()

    def with_new_choices(self, new: Sequence[NewChoice]) -> ItemSnapshot:
        """Return the item as it would be with `new` among its fields' choices.

        Raises:
            ValidationError: If a field cannot be given a choice, or the choice is
                blank, too long or already offered.
        """
        found = self
        for added in new:
            info = found.fields.get(added.target)
            if info is None or not info.addable:
                msg = f"'{added.target}' cannot be given a new choice."
                raise ValidationError(msg)
            value = added.value.strip()
            if not value or len(value) > MAX_CHOICE_LENGTH:
                msg = f"A choice needs 1 to {MAX_CHOICE_LENGTH} characters."
                raise ValidationError(msg)
            if fold(value) in {fold(option) for option in info.options}:
                msg = f"'{info.label}' already offers '{value}'."
                raise ValidationError(msg)
            wider = replace(info, options=(*info.options, value))
            found = replace(
                found,
                fields={**found.fields, added.target: wider},
                added_choices=(
                    *found.added_choices,
                    NewChoice(target=added.target, value=value),
                ),
            )
        return found

    def without_additions_to_types(self) -> ItemSnapshot:
        """Return the item with only its own fields able to gain choices."""
        fields = {
            key: info if info.own else replace(info, addable=False)
            for key, info in self.fields.items()
        }
        return replace(self, fields=fields)

    @property
    def taken_keys(self) -> list[str]:
        """Every key a new field cannot have."""
        return sorted({*self.fields, *self.reserved})

    def with_new_fields(self, new: Sequence[NewField]) -> ItemSnapshot:
        """Return the item as it would be with `new` among its own fields.

        Raises:
            ValidationError: If a key is unusable or taken, a name is missing, too
                long or in use, or a new field would hold tags.
        """
        found = self
        for added in new:
            label = added.label.strip()
            if not is_usable_key(added.key) or added.key in found.taken_keys:
                raise ValidationError(f"'{added.key}' cannot be a new field's key.")
            if not label or len(label) > MAX_LABEL_LENGTH:
                msg = f"A field needs a name of 1 to {MAX_LABEL_LENGTH} characters."
                raise ValidationError(msg)
            if plain(label) in {plain(info.label) for info in found.fields.values()}:
                msg = f"This item already has a field called '{label}'."
                raise ValidationError(msg)
            if added.kind is TargetKind.TAGS or added.kind in CHOICE_KINDS:
                msg = "A new field cannot hold tags or choices."
                raise ValidationError(msg)
            info = FieldInfo(kind=added.kind, label=label, own=True, new=True)
            found = replace(found, fields={**found.fields, added.key: info})
        return found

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


class Basis(StrEnum):
    """Why a source field was proposed to go where it does."""

    CHOSEN = "chosen"
    SAME_NAME = "same_name"
    SIMILAR_NAME = "similar_name"


@dataclass(frozen=True, kw_only=True)
class ReviewRow:
    """One source field and where it would go.

    `target` is the item field it goes to (or `None` when it goes nowhere), and
    `converted` the value that would be written there, which is what the person
    sees. A place known only by name has a target and no `converted` value until a match
    is chosen. `status` is how it stands against the item, `None` with nothing to write,
    and
    `options` are the item's fields that could take the value, for the person to pick.
    `basis` says why it goes there, `None` without a target.
    """

    source_field: str
    value: object
    target: str | None
    converted: object | None
    current: object | None
    status: FieldStatus | None
    ticked: bool
    options: tuple[str, ...]
    new_kinds: tuple[TargetKind, ...] = ()
    basis: Basis | None = None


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
    names: Mapping[str, Sequence[str]] | None = None,
) -> list[ReviewRow]:
    """Return a row for each field of `record`, in the source's order.

    A field goes where `mapping` (what was chosen for the item's type) says, else
    where it is proposed to go; a target the item no longer has, or one that cannot
    take the value, leaves the field unmapped. `hashes` are the digests kept at the
    last apply, by source field. `names` are what else the source's fields are
    called; a match that loose never takes a target another field has.
    """
    kinds = {key: info.kind for key, info in item.fields.items()}
    labels = {key: info.label for key, info in item.fields.items()}
    offered = {key: info.options for key, info in item.fields.items()}
    claimed = {
        chosen
        if (chosen := mapping.get(source_field)) in kinds
        else same_name(source_field, value, kinds, labels, offered)
        for source_field, value in record.items()
    }
    rows: list[ReviewRow] = []
    for source_field, value in record.items():
        options = tuple(
            key for key, kind in kinds.items() if fits(value, kind, offered[key])
        )
        chosen = mapping.get(source_field)
        basis = Basis.CHOSEN if chosen in kinds else Basis.SAME_NAME
        target = (
            chosen
            if chosen in kinds
            else same_name(source_field, value, kinds, labels, offered)
        )
        if target is None:
            loose = propose_target(
                source_field,
                value,
                kinds,
                labels,
                (names or {}).get(source_field, ()),
                offered,
            )
            if loose is not None and loose not in claimed:
                target = loose
                basis = Basis.SIMILAR_NAME
                claimed.add(loose)
        new_kinds = suggested_kinds(value)
        if target is None or not fits(value, kinds[target], offered[target]):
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
                    new_kinds=new_kinds,
                )
            )
            continue
        converted = convert(value, kinds[target], offered[target])
        # A place still to be looked up has somewhere to go and nothing to write.
        status = (
            None
            if converted is None
            else _status(target, converted, item, hashes.get(source_field))
        )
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
                new_kinds=new_kinds,
                basis=basis,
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
    # The item's own fields' definitions to write, which `new_fields` then join.
    own_schema: dict[str, Any] | None = None
    new_fields: tuple[NewField, ...] = ()
    # Choices to add before the values that use them are written.
    new_choices: tuple[NewChoice, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Whether writing these changes would leave the item as it is."""
        return (
            self.name is None
            and self.description is None
            and self.tags is None
            and self.attributes is None
            and self.own_schema is None
            and not self.new_fields
            and not self.new_choices
        )


def _holds(value: object, choice: str) -> bool:
    return choice in value if isinstance(value, list) else value == choice


def build_changes(item: ItemSnapshot, converted: Mapping[str, object]) -> ItemChanges:
    """Return the changes that writing `converted` (a value for each target) makes.

    A name and a description replace what the item has. Tags are added after the
    item's own, never repeating one. Any other target joins the item's details, and
    one that is a new field is added to the item.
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
    added_fields = tuple(
        NewField(key=key, label=info.label, kind=info.kind)
        for key, info in item.fields.items()
        if info.new and key in converted
    )
    return ItemChanges(
        name=name if isinstance(name, str) else None,
        description=description if isinstance(description, str) else None,
        tags=tags,
        attributes={**item.attributes, **custom} if custom else None,
        own_schema=own_definitions(item) if added_fields else None,
        new_fields=added_fields,
        new_choices=tuple(
            c for c in item.added_choices if _holds(converted.get(c.target), c.value)
        ),
    )


def own_definitions(item: ItemSnapshot) -> dict[str, Any]:
    """Return a copy of the definitions of the item's own fields, empty if none."""
    if not item.own_schema:
        return {"type": "object", "properties": {}}
    properties = dict(item.own_schema.get("properties") or {})
    return {**item.own_schema, "properties": properties}
