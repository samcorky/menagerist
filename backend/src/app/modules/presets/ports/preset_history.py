from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.presets.domain.preset_history import (
        PresetChange,
        PresetHistoryEntry,
    )
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class PresetHistory(Protocol):
    """Records and reads a preset's changes in the shared history.

    It is built over the same session as the change, so the entry commits or rolls
    back with it.
    """

    async def record(self, change: PresetChange, actor: Actor) -> None:
        """Add an entry for the change."""
        ...

    async def page(
        self, preset_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[PresetHistoryEntry]:
        """One page of the preset's entries in `scope`."""
        ...

    async def get(
        self, preset_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> PresetHistoryEntry | None:
        """One entry about the preset in `scope`, or `None`."""
        ...

    async def purge(self, preset_id: uuid.UUID) -> None:
        """Remove every entry of a preset that is deleted for good."""
        ...
