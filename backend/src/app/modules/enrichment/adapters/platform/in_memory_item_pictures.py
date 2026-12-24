"""An `ItemPictures` that keeps the pictures in a list.

For tests and local runs, and for a fill run, which only reads what the sources would
fill in and keeps no picture, so it holds none.
"""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.modules.enrichment.ports.item_pictures import HeldPictures, SavedPicture

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class KeptPicture:
    """One picture that was kept, and where."""

    file_id: uuid.UUID
    item_id: uuid.UUID
    picture: SavedPicture
    field_key: str | None
    as_cover: bool
    group_id: uuid.UUID | None = None


class InMemoryItemPictures:
    """Records each picture kept and file removed, answering with new file ids."""

    def __init__(self) -> None:
        """Start with nothing kept."""
        self.saved: list[KeptPicture] = []
        # Whether the item has a cover of its own that was not kept from a source.
        self.cover = False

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
        """Keep the picture and return its new file's id."""
        file_id = uuid.uuid7()
        self.saved.append(
            KeptPicture(
                file_id=file_id,
                item_id=item_id,
                picture=picture,
                field_key=field_key,
                as_cover=as_cover,
                group_id=group_id,
            )
        )
        return file_id

    async def held(self, actor: Actor, item_id: uuid.UUID) -> HeldPictures:
        """What is kept on the item."""
        here = [kept for kept in self.saved if kept.item_id == item_id]
        return HeldPictures(
            from_sources=frozenset(
                (kept.picture.provider, kept.picture.ref) for kept in here
            ),
            has_cover=self.cover or any(kept.as_cover for kept in here),
        )
