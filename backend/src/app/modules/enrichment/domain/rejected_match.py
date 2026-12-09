"""A source record a person said is not an item, so it is not offered again."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from app.shared_kernel.mixins import Identifiable, Owned, Timestamped


@dataclass(kw_only=True, eq=False)
class RejectedMatch(Identifiable, Owned, Timestamped):
    """One record of one source ruled out for one item.

    The title and a line of detail are kept as they were shown, so the rejection can
    be listed and undone without asking the source again.
    """

    item_id: uuid.UUID
    provider: str
    kind: str
    external_id: str
    title: str
    detail: str | None = None

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        item_id: uuid.UUID,
        provider: str,
        kind: str,
        external_id: str,
        title: str,
        detail: str | None = None,
    ) -> RejectedMatch:
        """Rule `external_id` out for `owner_id`'s `item_id`, generating its id."""
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            item_id=item_id,
            provider=provider,
            kind=kind,
            external_id=external_id,
            title=title,
            detail=detail,
            created_at=now,
            updated_at=now,
        )
