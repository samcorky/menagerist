"""Keep a preset's changes in the shared history, which the graph module owns."""

from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.presets.domain.preset_history import (
    PresetAction,
    PresetCause,
    PresetChange,
    PresetHistoryEntry,
)
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest

_KINDS = {
    PresetAction.CREATED: HistoryKind.PRESET_CREATED,
    PresetAction.UPDATED: HistoryKind.PRESET_UPDATED,
    PresetAction.DELETED: HistoryKind.PRESET_DELETED,
}
_ACTIONS = {kind: action for action, kind in _KINDS.items()}


def _entry(entry: HistoryEntry) -> PresetHistoryEntry:
    return PresetHistoryEntry(
        id=entry.id,
        preset_id=entry.subject_id,
        action=_ACTIONS[entry.kind],
        actor_id=entry.actor_id,
        via_token=entry.via_token,
        cause=PresetCause(entry.cause.value),
        changes=entry.changes,
        at=entry.at,
        undoes=entry.undoes,
    )


class GraphPresetHistory:
    """Writes and reads preset changes as history entries about the preset."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def record(self, change: PresetChange, actor: Actor) -> None:
        """Add the entry, owned by the preset's owner."""
        if self._repos.history is None:
            return
        await self._repos.history.add(
            HistoryEntry.for_subject(
                SubjectKind.PRESET,
                change.preset_id,
                change.owner_id,
                _KINDS[change.action],
                actor,
                change.changes,
                change.at,
                cause=ChangeCause(change.cause.value),
                undoes=change.undoes,
            )
        )

    async def page(
        self, preset_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[PresetHistoryEntry]:
        """One page of the preset's entries in `scope`."""
        if self._repos.history is None:
            return Page(items=[], total=0)
        found = await self._repos.history.page_for_subject(
            SubjectKind.PRESET, preset_id, scope=scope, page=page
        )
        return Page(
            items=[_entry(e) for e in found.items], total=found.total, next=found.next
        )

    async def get(
        self, preset_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> PresetHistoryEntry | None:
        """The entry, when it is about the preset and in `scope`."""
        if self._repos.history is None:
            return None
        found = await self._repos.history.get(entry_id, scope=scope)
        if (
            found is None
            or found.subject_kind is not SubjectKind.PRESET
            or found.subject_id != preset_id
        ):
            return None
        return _entry(found)

    async def purge(self, preset_id: uuid.UUID) -> None:
        """Remove every entry of the preset."""
        if self._repos.history is not None:
            await self._repos.history.purge_for_subject(preset_id)


def build_preset_history(session: AsyncSession) -> GraphPresetHistory:
    """The recorder over `session`, the one a preset change is made in."""
    return GraphPresetHistory(build_graph_repos(session))
