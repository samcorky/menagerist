"""Bring a deleted type back, with the items that lost it."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.list_node_history import HistorySort
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.undo_run import (
    UndoRun,
    UndoRunCommand,
    UndoRunOutcome,
)
from app.modules.graph.domain.errors import EdgeTypeNotFoundError, NodeTypeNotFoundError
from app.modules.graph.domain.history import HistoryKind, SubjectKind
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class UndoTypeDeletionCommand:
    """Request to undo the latest deletion of an item type or connection type."""

    subject_kind: SubjectKind
    type_id: uuid.UUID


class UndoTypeDeletion(
    CommandHandler[GraphUnitOfWork, UndoTypeDeletionCommand, UndoRunOutcome]
):
    """Undo a type's deletion as the run it was recorded in.

    The type goes first, then each item that lost it, so the items can take the type
    again. The outcome lists what could not be put back, as for any bulk undo.
    """

    access: ClassVar[Access] = Content(GraphPermission.TYPE_WRITE)

    def __init__(self, uow: GraphUnitOfWork, guard: AccessGuard, undo: UndoRun) -> None:
        super().__init__(uow, guard)
        self._undo = undo

    async def _handle(
        self, command: UndoTypeDeletionCommand, actor: Actor
    ) -> UndoRunOutcome:
        """Find the deletion, then undo its run."""
        is_node = command.subject_kind is SubjectKind.NODE_TYPE
        missing = NodeTypeNotFoundError if is_node else EdgeTypeNotFoundError
        async with self._uow as repos:
            deleted = (
                await repos.node_types.get_deleted(
                    command.type_id, scope=self.scope(actor)
                )
                if is_node
                else await repos.edge_types.get_deleted(
                    command.type_id, scope=self.scope(actor)
                )
            )
            if deleted is None or repos.history is None:
                raise missing(f"Type {command.type_id} not found")
            page = await repos.history.page_for_subject(
                command.subject_kind,
                command.type_id,
                scope=self.scope(actor),
                page=PageRequest(
                    limit=20, sort=HistorySort.CREATED_AT, order=SortOrder.DESC
                ),
            )
        entry = next(
            (e for e in page.items if e.kind is HistoryKind.TYPE_DELETED and e.run_id),
            None,
        )
        if entry is None or entry.run_id is None:
            raise missing(f"Type {command.type_id} has no deletion to undo")
        return await self._undo.handle(UndoRunCommand(run_id=entry.run_id), actor)
