from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.settings.domain.setting import SettingScope
    from app.modules.settings.domain.settings_history import (
        SettingsChange,
        SettingsHistoryEntry,
    )
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class SettingsHistory(Protocol):
    """Records and reads changes to settings in the shared history.

    It is built over the same session as the change, so the entry commits or rolls
    back with it.
    """

    async def record(self, change: SettingsChange, actor: Actor) -> None:
        """Add an entry for the change."""
        ...

    async def page(
        self,
        scope: SettingScope,
        owner_id: uuid.UUID | None,
        *,
        content: ContentFilter,
        page: PageRequest,
    ) -> Page[SettingsHistoryEntry]:
        """One page of the instance's, or one person's, entries in `content`."""
        ...
