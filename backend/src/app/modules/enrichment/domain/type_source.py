"""An outside source an item type is enriched from."""

import uuid
from collections.abc import Mapping, Sequence  # noqa: TC003
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from app.shared_kernel.errors import ValidationError
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped

MAX_MAPPING_ENTRIES: Final = 50


def _clean_mapping(mapping: Mapping[str, str]) -> dict[str, str]:
    """Return a copy of `mapping`, refusing blank names or too many entries."""
    if len(mapping) > MAX_MAPPING_ENTRIES:
        msg = f"a source maps at most {MAX_MAPPING_ENTRIES} fields"
        raise ValidationError(msg)
    for provider_field, item_field in mapping.items():
        if not provider_field.strip() or not item_field.strip():
            raise ValidationError("every mapped field needs both names")
    return dict(mapping)


def _clean_rank(rank: Mapping[str, int]) -> dict[str, int]:
    """Return a copy of `rank`, refusing blank fields, negative places or too many."""
    if len(rank) > MAX_MAPPING_ENTRIES:
        msg = f"a source is ranked for at most {MAX_MAPPING_ENTRIES} fields"
        raise ValidationError(msg)
    for target, place in rank.items():
        if not target.strip() or place < 0:
            raise ValidationError("every ranked field needs a name and a place from 0")
    return dict(rank)


@dataclass(kw_only=True, eq=False)
class TypeSource(Identifiable, Owned, Timestamped):
    """One source an item type is enriched from, and the kind of record it searches.

    A type has at most one per provider. `mapping` sends the provider's field names
    to the type's field keys; it may be empty until the person maps fields. `position`
    is the place in the order the type lists its sources, from 0: the first is the one
    used first and, where two sources give the same field, the one that wins.
    `field_rank` puts this source ahead for the fields it names: its place, from 0,
    among the sources that name the field. A field it does not name follows `position`.
    """

    type_id: uuid.UUID
    provider: str
    kind: str
    mapping: dict[str, str]
    position: int = 0
    field_rank: dict[str, int] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        type_id: uuid.UUID,
        provider: str,
        kind: str,
        mapping: Mapping[str, str],
        position: int = 0,
        field_rank: Mapping[str, int] | None = None,
    ) -> TypeSource:
        """Choose `provider` and `kind` for `owner_id`'s type, generating its id."""
        if not provider.strip():
            raise ValidationError("a source must name its provider")
        if not kind.strip():
            raise ValidationError("a source must name the kind of record")
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            type_id=type_id,
            provider=provider,
            kind=kind,
            mapping=_clean_mapping(mapping),
            position=position,
            field_rank=_clean_rank(field_rank or {}),
            created_at=now,
            updated_at=now,
        )

    def remap(self, mapping: Mapping[str, str]) -> None:
        """Remember where more of the source's fields go, replacing any already set."""
        with self.changing():
            self.mapping = _clean_mapping({**self.mapping, **mapping})


def field_order(sources: Sequence[TypeSource]) -> dict[str, list[str]]:
    """For each field a source ranks, the providers to take its value from, first first.

    Sources that rank a field come before those that do not, in the places they gave
    (ties by the type's order); the rest follow in the type's order, so a field nobody
    ranks takes its value from the first source that has one.
    """
    ordered = sorted(sources, key=lambda source: (source.position, source.provider))
    targets = sorted({target for source in ordered for target in source.field_rank})
    return {
        target: [
            source.provider
            for source in sorted(
                ordered,
                key=lambda source: (
                    (0, source.field_rank[target])
                    if target in source.field_rank
                    else (1, source.position)
                ),
            )
        ]
        for target in targets
    }
