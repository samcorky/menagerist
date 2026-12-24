from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class SavedPicture:
    """A source's picture to keep as an item's own file, and where it came from.

    `provider` and `ref` say which source and which of its pictures, so the saved file
    can be credited to them.
    """

    filename: str
    content_type: str
    data: bytes
    provider: str
    ref: str


@dataclass(frozen=True, kw_only=True)
class HeldPictures:
    """What an item already holds: which source pictures, and whether it has a cover."""

    from_sources: frozenset[tuple[str, str]] = frozenset()
    has_cover: bool = False


class ItemPictures(Protocol):
    """Enrichment's way to keep a picture on an item, not knowing how files are kept."""

    async def save(
        self,
        actor: Actor,
        item_id: uuid.UUID,
        picture: SavedPicture,
        *,
        field_key: str | None,
        as_cover: bool,
        group_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """Attach the picture to the item and return the new file's id.

        It goes in the set `field_key` names (none: the default set), and becomes the
        item's cover when `as_cover`. `group_id` names the applied review it is kept
        for, so the history can undo them together.

        Raises:
            NotFoundError: If the item cannot be seen or changed.
        """
        ...

    async def held(self, actor: Actor, item_id: uuid.UUID) -> HeldPictures:
        """What the item already holds: source pictures, and whether it has a cover."""
        ...

    async def remove(self, actor: Actor, file_ids: Sequence[uuid.UUID]) -> None:
        """Delete files this module attached, ignoring any already gone."""
        ...
