"""Undo an import, on the worker.

What was added to the person's things goes through `ImportUndoer`. What is put right
here is the import's own memory of them, its source links, so that a corrected file
can be imported again.
"""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.transfer.application.item_import import source_name
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.domain.item_import import ImportOptions, UndoOutcome
from app.modules.transfer.ports.import_undoer import ImportUndoer  # noqa: TC001
from app.modules.transfer.ports.unit_of_work import TransferUnitOfWork
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    from app.modules.transfer.domain.source_link import SourceLink
    from app.modules.transfer.ports.import_undoer import TakenBack
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter

logger = structlog.get_logger()


@dataclass(frozen=True, kw_only=True)
class UndoItemImportCommand:
    """An import to undo now, with the options it ran with."""

    import_id: uuid.UUID
    options: ImportOptions | None


class UndoItemImport(
    CommandHandler[TransferUnitOfWork, UndoItemImportCommand, UndoOutcome]
):
    """Take back what an import did, then what it remembers of it.

    A link to something that has gone is removed, or the next import of the same key
    would leave it out as deleted by the person. A field that has its old value back
    has its old digest too, or it would read as edited. Repeating it is safe.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    def __init__(
        self,
        uow: TransferUnitOfWork,
        guard: AccessGuard,
        undoer: ImportUndoer,
        progress: ProgressReporter = NULL_PROGRESS,
    ) -> None:
        """Initialise with the links' unit of work and what takes things back."""
        super().__init__(uow, guard)
        self._undoer = undoer
        self._progress = progress

    async def _handle(
        self, request: UndoItemImportCommand, actor: Actor
    ) -> UndoOutcome:
        """Undo in the other modules first: the links say nothing until that is done."""
        done = await self._undoer.undo(request.import_id, actor, self._progress)
        # Only a CSV with a key column keeps links.
        if request.options is not None and request.options.key_field is not None:
            source = source_name(request.options.item_type, request.options.key_field)
            await self._put_links_right(done, source, ContentFilter.of(actor.id))
        return done.outcome

    async def _put_links_right(
        self, done: TakenBack, source: str, scope: ContentFilter
    ) -> None:
        async with self._uow as repos:
            forgotten = await repos.links.list_for_entities(done.gone, scope=scope)
            await repos.links.delete([link.id for link in forgotten])
            for link in await repos.links.list_for_entities(done.reverted, scope=scope):
                if link.source == source:
                    _restore_digests(link, done)
                    await repos.links.save(link)
            await self._uow.commit()
        logger.info("source links forgotten", count=len(forgotten))


def _restore_digests(link: SourceLink, done: TakenBack) -> None:
    """Make each field that went back read as last imported with the value it has."""
    for key, value in done.reverted[link.entity_id].items():
        if value is None:
            link.fields.pop(key, None)
        else:
            link.fields[key] = value_hash(value)
    link.touch()
