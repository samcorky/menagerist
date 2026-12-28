"""The graph module's history, to put back what an enrich run wrote into items."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.modules.graph.adapters.api.dependencies import get_undo_run_use_case
from app.modules.graph.application.undo_run import UndoRun, UndoRunCommand
from app.modules.graph.domain.errors import HistoryEntryNotFoundError

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor


class GraphRunWrites:
    """Puts back an enrich run's writes through the graph module's own bulk undo."""

    def __init__(self, undo: UndoRun) -> None:
        self._undo = undo

    async def put_back(self, run_id: uuid.UUID, actor: Actor) -> int:
        """Undo the run's entries; return how many items had something put back."""
        try:
            outcome = await self._undo.handle(UndoRunCommand(run_id=run_id), actor)
        except HistoryEntryNotFoundError:
            # It wrote nothing, or it has been put back already.
            return 0
        return len({done.subject_id for done in outcome.items if done.restored})


def get_run_writes(
    undo: Annotated[UndoRun, Depends(get_undo_run_use_case)],
) -> GraphRunWrites:
    """Build the run writes over the graph's bulk undo."""
    return GraphRunWrites(undo)
