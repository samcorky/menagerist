"""Dict-backed `AreaRepository`."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.graph.domain.area import Area
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryAreaRepository:
    """Areas held in a dictionary."""

    def __init__(self) -> None:
        self._areas: dict[uuid.UUID, Area] = {}

    async def add(self, area: Area) -> None:
        """Keep a new area."""
        self._areas[area.id] = area

    async def get(self, area_id: uuid.UUID, *, scope: ContentFilter) -> Area | None:
        """Return the area, or None if there is none in `scope`."""
        found = self._areas.get(area_id)
        return found if found is not None and scope.covers(found.owner_id) else None

    async def list(self, *, scope: ContentFilter) -> builtins.list[Area]:
        """Return every area in `scope`, by name and then id."""
        return sorted(
            (a for a in self._areas.values() if scope.covers(a.owner_id)),
            key=lambda a: (a.name, a.id),
        )

    async def save(self, area: Area) -> None:
        """Keep the changes to an area already held."""
        self._areas[area.id] = area

    async def delete(self, area_id: uuid.UUID) -> None:
        """Forget the area."""
        self._areas.pop(area_id, None)
