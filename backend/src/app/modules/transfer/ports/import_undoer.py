import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from app.modules.transfer.domain.item_import import UndoOutcome

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter


@dataclass(frozen=True, kw_only=True)
class TakenBack:
    """What undoing an import did, with what its source links are put right by."""

    outcome: UndoOutcome
    # The items and connections it made that are not there any more.
    gone: frozenset[uuid.UUID] = frozenset()
    # For each item it changed, the fields holding their old value again (`None` when
    # that was empty).
    reverted: Mapping[uuid.UUID, Mapping[str, Any]] = field(default_factory=dict)


class ImportUndoer(Protocol):
    """Takes back what an import did, in the modules that hold it."""

    async def did_anything(self, import_id: uuid.UUID) -> bool:
        """Whether the import did anything that can be undone."""
        ...

    async def undo(
        self, import_id: uuid.UUID, actor: Actor, progress: ProgressReporter
    ) -> TakenBack:
        """Take it all back as `actor`; safe to repeat after an interruption.

        Progress is reported but not ended, as the import has its own part to do.
        """
        ...
