"""What a change to an item's pictures and files says, for the item's history.

Only events are kept, never file contents: which file, by its asset id, hash, name,
type and size. The asset id is the entry's subject, so a later undo can find the file.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.modules.media.domain.media_attachment import AttachmentTarget
from app.shared_kernel.changes import Changes, changes_between

if TYPE_CHECKING:
    from app.modules.media.domain.media_asset import MediaAsset


class MediaAction(StrEnum):
    """What happened to a file on an item."""

    ADDED = "added"
    REMOVED = "removed"
    UPDATED = "updated"


@dataclass(frozen=True, kw_only=True)
class Origin:
    """Why a change was made: set by an undo, which names the entry it puts back.

    `group_id` names the applied review the change belongs to.
    """

    cause: str = "edit"
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None
    group_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class MediaChange:
    """One change to a file attached to an item or connection."""

    action: MediaAction
    asset_id: uuid.UUID
    target_type: AttachmentTarget
    target_id: uuid.UUID
    changes: Changes
    origin: Origin = Origin()


def media_values(asset: MediaAsset, *, cover: bool = False) -> dict[str, Any]:
    """A flat copy of what a history entry keeps of an attached file."""
    return {
        "filename": asset.filename,
        "content_type": asset.content_type,
        "size": asset.size,
        "sha256": asset.sha256,
        "cover": cover,
    }


def added(
    asset: MediaAsset,
    target_type: AttachmentTarget,
    target_id: uuid.UUID,
    *,
    cover: bool,
) -> MediaChange:
    """A file joined an item, with everything kept about it as new."""
    return MediaChange(
        action=MediaAction.ADDED,
        asset_id=asset.id,
        target_type=target_type,
        target_id=target_id,
        changes=changes_between({}, media_values(asset, cover=cover)),
    )


def removed(
    asset: MediaAsset,
    target_type: AttachmentTarget,
    target_id: uuid.UUID,
    *,
    cover: bool,
) -> MediaChange:
    """A file left an item, with everything kept about it as the old value."""
    return MediaChange(
        action=MediaAction.REMOVED,
        asset_id=asset.id,
        target_type=target_type,
        target_id=target_id,
        changes=changes_between(media_values(asset, cover=cover), {}),
    )


def updated(
    asset: MediaAsset,
    target_type: AttachmentTarget,
    target_id: uuid.UUID,
    *,
    old: dict[str, Any],
    new: dict[str, Any],
) -> MediaChange:
    """A file kept on an item changed its name or whether it is the cover."""
    return MediaChange(
        action=MediaAction.UPDATED,
        asset_id=asset.id,
        target_type=target_type,
        target_id=target_id,
        changes=changes_between(old, new),
    )
