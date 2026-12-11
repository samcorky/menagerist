import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from app.shared_kernel.errors import ValidationError
from app.shared_kernel.mixins import Identifiable, Timestamped

# A set is named by the key of a media field of the item's type: lower case letters,
# digits, `-` and `_`, starting with a letter or digit, at most 64.
_FIELD_KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def _checked_field_key(field_key: str | None) -> str | None:
    if field_key is not None and _FIELD_KEY.fullmatch(field_key) is None:
        raise ValidationError("A set must be a plain field key")
    return field_key


class AttachmentTarget(StrEnum):
    """Which entity type a media asset is attached to."""

    NODE = "node"
    EDGE = "edge"


class AttachmentKey(StrEnum):
    """Well-known slot labels for a media attachment."""

    COVER = "cover"


@dataclass(kw_only=True, eq=False)
class MediaAttachment(Identifiable, Timestamped):
    """Link between a media asset and a target entity."""

    asset_id: uuid.UUID
    target_type: AttachmentTarget
    target_id: uuid.UUID
    attribute_key: AttachmentKey | None = field(default=None)
    # The media field this belongs to (its set); none is the item's default set. The
    # cover marker above is separate, so a picture can be the cover and be in a set.
    field_key: str | None = field(default=None)
    # The attached picture's position, passed on from its upload and never saved.
    taken_at: tuple[float, float] | None = field(default=None)

    def __post_init__(self) -> None:
        """Refuse a set that is not a plain field key."""
        _checked_field_key(self.field_key)

    def move_to_set(self, field_key: str | None) -> None:
        """Put this attachment in another set, or in the default set with none."""
        _checked_field_key(field_key)
        with self.changing():
            self.field_key = field_key

    def mark_as_cover(self) -> None:
        """Flag this attachment as the target's cover."""
        with self.changing():
            self.attribute_key = AttachmentKey.COVER

    def clear_attribute_key(self) -> None:
        """Clear this attachment's slot label without detaching it."""
        with self.changing():
            self.attribute_key = None

    @classmethod
    def for_target(
        cls,
        *,
        asset_id: uuid.UUID,
        target_type: AttachmentTarget,
        target_id: uuid.UUID,
        attribute_key: AttachmentKey | None = None,
        field_key: str | None = None,
    ) -> MediaAttachment:
        """Create an attachment for any target type."""
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            asset_id=asset_id,
            target_type=target_type,
            target_id=target_id,
            attribute_key=attribute_key,
            field_key=field_key,
            created_at=now,
            updated_at=now,
        )

    @classmethod
    def for_node(
        cls,
        *,
        asset_id: uuid.UUID,
        node_id: uuid.UUID,
        attribute_key: AttachmentKey | None = None,
        field_key: str | None = None,
    ) -> MediaAttachment:
        """Create an attachment targeting a node."""
        return cls.for_target(
            asset_id=asset_id,
            target_type=AttachmentTarget.NODE,
            target_id=node_id,
            attribute_key=attribute_key,
            field_key=field_key,
        )

    @classmethod
    def for_edge(
        cls,
        *,
        asset_id: uuid.UUID,
        edge_id: uuid.UUID,
        attribute_key: AttachmentKey | None = None,
        field_key: str | None = None,
    ) -> MediaAttachment:
        """Create an attachment targeting an edge."""
        return cls.for_target(
            asset_id=asset_id,
            target_type=AttachmentTarget.EDGE,
            target_id=edge_id,
            attribute_key=attribute_key,
            field_key=field_key,
        )
