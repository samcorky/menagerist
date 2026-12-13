"""Keeping the areas people search inside."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.graph.domain.area import Area
    from app.shared_kernel.content_filter import ContentFilter


class AreaRepository(Protocol):
    """Areas, each owned by one person."""

    async def add(self, area: Area) -> None:
        """Keep a new area."""
        ...

    async def get(self, area_id: uuid.UUID, *, scope: ContentFilter) -> Area | None:
        """Return the area, or None if there is none in `scope`."""
        ...

    async def list(self, *, scope: ContentFilter) -> builtins.list[Area]:
        """Return every area in `scope`, by name and then id."""
        ...

    async def delete(self, area_id: uuid.UUID) -> None:
        """Forget the area."""
        ...
