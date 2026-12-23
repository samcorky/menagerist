"""Put back what a whole bulk run changed, item by item, where it still stands."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.restore_node import RestoreNode, RestoreNodeCommand
from app.modules.graph.application.undo_item_change import update_for
from app.modules.graph.domain.errors import HistoryEntryNotFoundError
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    item_values,
)
from app.modules.graph.domain.undo import Skipped, SkipReason, plan_undo
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import DomainError

if TYPE_CHECKING:
    from app.modules.graph.application.update_node import UpdateNode
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UndoRunCommand:
    """Request to put back everything one bulk run did."""

    run_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class RunItemOutcome:
    """What an undo did for one entry of the run."""

    entry_id: uuid.UUID
    item_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]
    undeleted: bool = False


@dataclass(frozen=True, kw_only=True)
class UndoRunOutcome:
    """What undoing a run did: the run it is recorded under, and each entry."""

    run_id: uuid.UUID
    undo_run_id: uuid.UUID
    items: tuple[RunItemOutcome, ...]


class UndoRun(CommandHandler[GraphUnitOfWork, UndoRunCommand, UndoRunOutcome]):
    """Undo a bulk action as new changes that share one run and name what they undo.

    Each item is judged on its own, as for a single entry: a value that has changed
    since is left, and an item that cannot be put back does not stop the others.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        update: UpdateNode,
        restore: RestoreNode,
    ) -> None:
        super().__init__(uow, guard)
        self._update = update
        self._restore = restore

    async def _handle(self, command: UndoRunCommand, actor: Actor) -> UndoRunOutcome:
        """Undo each entry of the run, newest first, under a new run."""
        scope = self.scope(actor)
        async with self._uow as repos:
            entries = (
                []
                if repos.history is None
                else await repos.history.list_for_run(command.run_id, scope=scope)
            )
        if not entries:
            raise HistoryEntryNotFoundError("That bulk action was not found")
        undo_run = uuid.uuid7()
        outcomes = [
            await self._undo_entry(entry, undo_run, actor)
            for entry in reversed(entries)
        ]
        return UndoRunOutcome(
            run_id=command.run_id, undo_run_id=undo_run, items=tuple(outcomes)
        )

    async def _undo_entry(
        self, entry: HistoryEntry, undo_run: uuid.UUID, actor: Actor
    ) -> RunItemOutcome:
        """Put back one entry; whatever cannot be is reported, not raised."""
        try:
            if entry.subject_kind is SubjectKind.ITEM:
                if entry.kind is HistoryKind.ITEM_UPDATED:
                    return await self._undo_update(entry, undo_run, actor)
                if entry.kind is HistoryKind.ITEM_DELETED:
                    return await self._undo_delete(entry, undo_run, actor)
        except DomainError as error:
            logger.info("undo refused", entry_id=entry.id, error=str(error))
            return _left(entry, SkipReason.NOT_ALLOWED)
        return _left(entry, SkipReason.NOT_UNDOABLE)

    async def _undo_update(
        self, entry: HistoryEntry, undo_run: uuid.UUID, actor: Actor
    ) -> RunItemOutcome:
        async with self._uow as repos:
            node = await repos.nodes.get(entry.subject_id, scope=self.scope(actor))
        if node is None:
            return _left(entry, SkipReason.NOT_ALLOWED)
        plan = plan_undo(entry.changes, item_values(node))
        if not plan.restore:
            return RunItemOutcome(
                entry_id=entry.id,
                item_id=node.id,
                restored=(),
                skipped=plan.skipped,
            )
        command = update_for(node, plan.restore, entry)
        command.run_id = undo_run
        await self._update.handle(command, actor)
        return RunItemOutcome(
            entry_id=entry.id,
            item_id=node.id,
            restored=tuple(plan.restore),
            skipped=plan.skipped,
        )

    async def _undo_delete(
        self, entry: HistoryEntry, undo_run: uuid.UUID, actor: Actor
    ) -> RunItemOutcome:
        await self._restore.handle(
            RestoreNodeCommand(
                node_id=entry.subject_id,
                cause=ChangeCause.UNDO,
                run_id=undo_run,
                undoes=entry.id,
            ),
            actor,
        )
        return RunItemOutcome(
            entry_id=entry.id,
            item_id=entry.subject_id,
            restored=(),
            skipped=(),
            undeleted=True,
        )


def _left(entry: HistoryEntry, reason: SkipReason) -> RunItemOutcome:
    """An entry that was not put back, for a stated reason."""
    return RunItemOutcome(
        entry_id=entry.id,
        item_id=entry.subject_id,
        restored=(),
        skipped=(Skipped(field=entry.kind.value, reason=reason),),
    )
