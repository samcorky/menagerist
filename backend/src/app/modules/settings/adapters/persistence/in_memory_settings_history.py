import uuid
from typing import TYPE_CHECKING

from app.modules.settings.domain.settings_history import (
    SettingsChange,
    SettingsHistoryEntry,
)
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    from app.modules.settings.domain.setting import SettingScope
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest


class InMemorySettingsHistory:
    """Keeps recorded changes in a list, for tests."""

    def __init__(self) -> None:
        self.recorded: list[tuple[SettingsChange, Actor]] = []

    async def record(self, change: SettingsChange, actor: Actor) -> None:
        """Remember the change."""
        self.recorded.append((change, actor))

    async def page(
        self,
        scope: SettingScope,
        owner_id: uuid.UUID | None,
        *,
        content: ContentFilter,
        page: PageRequest,
    ) -> Page[SettingsHistoryEntry]:
        """The entries of one owner in `content`, newest first, on one page."""
        entries = [
            SettingsHistoryEntry(
                id=uuid.uuid7(),
                action=change.action,
                actor_id=actor.id,
                via_token=actor.grants is not None,
                cause=change.cause,
                changes=change.changes,
                at=change.at,
            )
            for change, actor in reversed(self.recorded)
            if change.scope is scope
            and change.owner_id == owner_id
            and content.covers(change.owner_id)
        ]
        return Page(items=entries, total=len(entries))
