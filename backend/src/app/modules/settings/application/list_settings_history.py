"""List the changes recorded for the instance's settings or for one person's own."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.settings.application.permissions import SettingsPermission
from app.modules.settings.domain.setting import SettingScope
from app.modules.settings.domain.settings_history import SettingsHistoryEntry
from app.modules.settings.ports.settings_history import SettingsHistory
from app.shared_kernel.access import Access, OwnAccount, Requires
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, PagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


class SettingsHistorySort(StrEnum):
    """What a settings history can be sorted by: when each change happened."""

    CREATED_AT = "created_at"


@dataclass(kw_only=True)
class ListSettingsHistoryQuery(PagedQuery[SettingsHistorySort]):
    """Request for a page of a settings history, newest first unless asked."""

    order: SortOrder = SortOrder.DESC


class ListSettingsHistory(
    QueryHandler[SettingsHistory, ListSettingsHistoryQuery, Page[SettingsHistoryEntry]]
):
    """The instance settings' changes, for whoever may read the settings."""

    access: ClassVar[Access] = Requires(SettingsPermission.READ)

    async def _handle(
        self, query: ListSettingsHistoryQuery, actor: Actor
    ) -> Page[SettingsHistoryEntry]:
        """Read one page of what administrators changed."""
        return await self._repos.page(
            SettingScope.INSTANCE,
            None,
            content=ContentFilter.everyone(),
            page=query.page_request(SettingsHistorySort.CREATED_AT),
        )


class ListMySettingsHistory(
    QueryHandler[SettingsHistory, ListSettingsHistoryQuery, Page[SettingsHistoryEntry]]
):
    """A person's own settings changes, which only they can read."""

    access: ClassVar[Access] = OwnAccount()

    async def _handle(
        self, query: ListSettingsHistoryQuery, actor: Actor
    ) -> Page[SettingsHistoryEntry]:
        """Read one page of what this person changed in their own settings."""
        return await self._repos.page(
            SettingScope.USER,
            actor.id,
            content=ContentFilter.of(actor.id),
            page=query.page_request(SettingsHistorySort.CREATED_AT),
        )
