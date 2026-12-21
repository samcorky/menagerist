from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class CoverSize:
    """One of the larger thumbnails kept beside a cover's small one."""

    width: int
    height: int
    url: str


@dataclass(frozen=True, kw_only=True)
class CoverThumbnail:
    """Where an item's cover thumbnail is served, and the larger ones, if any."""

    url: str
    sizes: tuple[CoverSize, ...] = ()


@dataclass(frozen=True, kw_only=True)
class SourcePicture:
    """The picture a source offers for an item's matched record."""

    provider: str
    ref: str
    # Where the picture is served, so a card can load it without asking the source.
    url: str


class ItemCovers(Protocol):
    """What other modules hold about the pictures of items shown in a list."""

    async def thumbnails(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, CoverThumbnail]:
        """Return where each item's cover thumbnail can be fetched.

        One lookup for every item. An item with no cover, or none the actor may
        see, or a cover with no thumbnail, is left out.
        """
        ...

    async def source_pictures(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, SourcePicture]:
        """Return the picture a source offers for each item, to show live.

        One lookup for every item. An item matched to no source with a picture, or
        only to sources that are off, is left out.
        """
        ...
