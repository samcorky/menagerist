"""Keep settings changes in the shared history, which the graph module owns."""

import uuid
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.settings.domain.setting import SettingScope
from app.modules.settings.domain.settings_history import (
    SettingsAction,
    SettingsCause,
    SettingsChange,
    SettingsHistoryEntry,
)
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest

# The instance has one history, so it needs one subject id.
INSTANCE_SUBJECT_ID = uuid.UUID("0197f5a0-0000-7000-8000-000000000001")

_KINDS = {
    SettingsAction.UPDATED: HistoryKind.SETTINGS_UPDATED,
    SettingsAction.RESET: HistoryKind.SETTINGS_RESET,
}
_ACTIONS = {kind: action for action, kind in _KINDS.items()}
_SUBJECTS = {
    SettingScope.INSTANCE: SubjectKind.INSTANCE_SETTINGS,
    SettingScope.USER: SubjectKind.USER_SETTINGS,
}


def _subject_id(owner_id: uuid.UUID | None) -> uuid.UUID:
    return INSTANCE_SUBJECT_ID if owner_id is None else owner_id


def _entry(entry: HistoryEntry) -> SettingsHistoryEntry:
    return SettingsHistoryEntry(
        id=entry.id,
        action=_ACTIONS[entry.kind],
        actor_id=entry.actor_id,
        via_token=entry.via_token,
        cause=SettingsCause(entry.cause.value),
        changes=entry.changes,
        at=entry.at,
    )


class GraphSettingsHistory:
    """Writes and reads settings changes as history entries."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def record(self, change: SettingsChange, actor: Actor) -> None:
        """Add the entry, owned by the person whose settings changed."""
        if self._repos.history is None:
            return
        await self._repos.history.add(
            HistoryEntry.for_subject(
                _SUBJECTS[change.scope],
                _subject_id(change.owner_id),
                change.owner_id,
                _KINDS[change.action],
                actor,
                change.changes,
                change.at,
                cause=ChangeCause(change.cause.value),
            )
        )

    async def page(
        self,
        scope: SettingScope,
        owner_id: uuid.UUID | None,
        *,
        content: ContentFilter,
        page: PageRequest,
    ) -> Page[SettingsHistoryEntry]:
        """One page of the entries of the instance or one person, in `content`."""
        if self._repos.history is None:
            return Page(items=[], total=0)
        found = await self._repos.history.page_for_subject(
            _SUBJECTS[scope], _subject_id(owner_id), scope=content, page=page
        )
        return Page(
            items=[_entry(e) for e in found.items], total=found.total, next=found.next
        )


def build_settings_history(session: AsyncSession) -> GraphSettingsHistory:
    """The recorder over `session`, the one a settings change is made in."""
    return GraphSettingsHistory(build_graph_repos(session))
