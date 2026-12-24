"""The graph module's way of putting back a change to an item's match to a source."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.graph_item_types import SessionItemTypes
from app.entrypoints.api.shared.bridges.link_history import build_link_history
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_enrichment_uow,
)
from app.modules.enrichment.application.undo_link_change import (
    UndoLinkChange,
    UndoLinkChangeCommand,
)
from app.modules.enrichment.domain.link_history import LinkAction
from app.modules.graph.domain.history import HistoryKind
from app.modules.graph.domain.undo import FileUndone, Skipped, SkipReason
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

_ACTIONS = {
    HistoryKind.LINK_ADDED: LinkAction.ADDED,
    HistoryKind.LINK_UPDATED: LinkAction.UPDATED,
    HistoryKind.LINK_REMOVED: LinkAction.REMOVED,
}


class EnrichmentLinkUndo:
    """Undoes an entry about a match through the enrichment module's own use case."""

    def __init__(self, undo: UndoLinkChange) -> None:
        self._undo = undo

    async def undo(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> FileUndone:
        """Put the change back on the item the match belongs to."""
        outcome = await self._undo.handle(
            UndoLinkChangeCommand(
                entry_id=entry.id,
                action=_ACTIONS[entry.kind],
                link_id=entry.subject_id,
                item_id=entry.item_ids[0],
                changes=entry.changes,
                run_id=run_id,
            ),
            actor,
        )
        return FileUndone(
            reversed=outcome.reversed,
            restored=outcome.restored,
            skipped=tuple(
                Skipped(field=name, reason=SkipReason(reason.value))
                for name, reason in outcome.skipped
            ),
        )


def get_link_undo(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> EnrichmentLinkUndo:
    """The link undo for a request.

    Built from the session rather than from the enrichment module's own dependencies,
    which reach back into the graph's.
    """
    return EnrichmentLinkUndo(
        UndoLinkChange(
            create_enrichment_uow(session_factory, build_link_history),
            guard,
            SessionItemTypes(session_factory),
        )
    )
