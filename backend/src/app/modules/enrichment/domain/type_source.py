"""An outside source an item type is enriched from."""

import uuid
from collections.abc import Mapping  # noqa: TC003
from dataclasses import dataclass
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


@dataclass(kw_only=True, eq=False)
class TypeSource(Identifiable, Owned, Timestamped):
    """One source an item type is enriched from, and the kind of record it searches.

    A type has at most one per provider. `mapping` sends the provider's field names
    to the type's field keys; it may be empty until the person maps fields. `position`
    is the place in the order the type lists its sources, from 0: the first is the one
    used first and, where two sources give the same field, the one that wins.
    """

    type_id: uuid.UUID
    provider: str
    kind: str
    mapping: dict[str, str]
    position: int = 0

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        type_id: uuid.UUID,
        provider: str,
        kind: str,
        mapping: Mapping[str, str],
        position: int = 0,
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
            created_at=now,
            updated_at=now,
        )

    def remap(self, mapping: Mapping[str, str]) -> None:
        """Remember where more of the source's fields go, replacing any already set."""
        with self.changing():
            self.mapping = _clean_mapping({**self.mapping, **mapping})
