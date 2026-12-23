"""List the changes recorded for one preset, newest first."""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.presets.application.permissions import PresetPermission
from app.modules.presets.domain.errors import PresetNotFoundError
from app.modules.presets.domain.preset_history import PresetHistoryEntry
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.paging import Page, PagedQuery, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


class PresetHistorySort(StrEnum):
    """What a preset's history can be sorted by: when each change happened."""

    CREATED_AT = "created_at"


@dataclass(kw_only=True)
class ListPresetHistoryQuery(PagedQuery[PresetHistorySort]):
    """Request for a page of a preset's history, newest first unless asked."""

    preset_id: uuid.UUID
    order: SortOrder = SortOrder.DESC


class ListPresetHistory(
    QueryHandler[PresetRepos, ListPresetHistoryQuery, Page[PresetHistoryEntry]]
):
    """A preset's own changes, for whoever can read the preset."""

    access: ClassVar[Access] = Content(PresetPermission.PRESET_READ)

    async def _handle(
        self, query: ListPresetHistoryQuery, actor: Actor
    ) -> Page[PresetHistoryEntry]:
        """Check the preset is visible, then read one page of what concerns it."""
        scope = self.scope(actor)
        if await self._repos.presets.get(query.preset_id, scope=scope) is None:
            raise PresetNotFoundError(f"Preset {query.preset_id} not found")
        if self._repos.history is None:
            return Page(items=[], total=0)
        return await self._repos.history.page(
            query.preset_id,
            scope=scope,
            page=query.page_request(PresetHistorySort.CREATED_AT),
        )
