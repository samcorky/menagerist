from typing import TYPE_CHECKING

from app.modules.graph.ports.item_covers import CoverSize, CoverThumbnail, SourcePicture

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.shared_kernel.actor import Actor


class InMemoryItemCovers:
    """Dict-backed ItemCovers for tests; `asked` records each lookup."""

    def __init__(self) -> None:
        self._thumbnails: dict[uuid.UUID, CoverThumbnail] = {}
        self._pictures: dict[uuid.UUID, SourcePicture] = {}
        self.asked: list[list[uuid.UUID]] = []
        self.asked_pictures: list[list[uuid.UUID]] = []

    def set(
        self, item_id: uuid.UUID, url: str, sizes: tuple[CoverSize, ...] = ()
    ) -> None:
        """Give an item a cover thumbnail at `url`, with larger ones if given."""
        self._thumbnails[item_id] = CoverThumbnail(url=url, sizes=sizes)

    def set_source_picture(self, item_id: uuid.UUID, provider: str, ref: str) -> None:
        """Give an item a source picture."""
        self._pictures[item_id] = SourcePicture(
            provider=provider, ref=ref, url=f"/images/{provider}/{ref}"
        )

    async def source_pictures(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, SourcePicture]:
        """Return the source picture of each listed item that has one."""
        self.asked_pictures.append(list(item_ids))
        return {i: self._pictures[i] for i in item_ids if i in self._pictures}

    async def thumbnails(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, CoverThumbnail]:
        """Return the thumbnail of each listed item that has one."""
        self.asked.append(list(item_ids))
        return {i: self._thumbnails[i] for i in item_ids if i in self._thumbnails}
