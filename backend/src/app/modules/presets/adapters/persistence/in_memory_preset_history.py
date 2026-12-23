import uuid
from typing import TYPE_CHECKING

from app.modules.presets.domain.preset_history import PresetChange, PresetHistoryEntry
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest


class InMemoryPresetHistory:
    """Keeps recorded changes in a list, for tests."""

    def __init__(self) -> None:
        self.recorded: list[tuple[PresetChange, Actor]] = []
        self._ids: dict[int, uuid.UUID] = {}

    async def record(self, change: PresetChange, actor: Actor) -> None:
        """Remember the change."""
        self._ids[id(change)] = uuid.uuid7()
        self.recorded.append((change, actor))

    async def page(
        self, preset_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[PresetHistoryEntry]:
        """The preset's entries in `scope`, newest first, on one page."""
        entries = [
            self._entry(change, actor)
            for change, actor in reversed(self.recorded)
            if change.preset_id == preset_id and scope.covers(change.owner_id)
        ]
        return Page(items=entries, total=len(entries))

    async def get(
        self, preset_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> PresetHistoryEntry | None:
        """The entry, when it is about the preset and in `scope`."""
        for change, actor in self.recorded:
            entry = self._entry(change, actor)
            if (
                entry.id == entry_id
                and change.preset_id == preset_id
                and scope.covers(change.owner_id)
            ):
                return entry
        return None

    def _entry(self, change: PresetChange, actor: Actor) -> PresetHistoryEntry:
        return PresetHistoryEntry(
            id=self._ids[id(change)],
            preset_id=change.preset_id,
            action=change.action,
            actor_id=actor.id,
            via_token=actor.grants is not None,
            cause=change.cause,
            changes=change.changes,
            at=change.at,
            undoes=change.undoes,
        )

    async def purge(self, preset_id: uuid.UUID) -> None:
        """Forget the preset's entries."""
        self.recorded = [p for p in self.recorded if p[0].preset_id != preset_id]
