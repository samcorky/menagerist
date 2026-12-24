"""Put back an earlier change to an item's match to a source."""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.link_history import (
    LinkAction,
    Origin,
    link_values,
    put_back,
    state_of,
)
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.changes import Changes
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


class Left(StrEnum):
    """Why part of an undo was left alone."""

    CHANGED_SINCE = "changed_since"


@dataclass(kw_only=True)
class UndoLinkChangeCommand:
    """Request to put back one recorded change to an item's link to a source."""

    entry_id: uuid.UUID
    action: LinkAction
    link_id: uuid.UUID
    item_id: uuid.UUID
    changes: Changes
    run_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class UndoLinkOutcome:
    """What was put back: a whole addition or removal, or named values."""

    reversed: bool = False
    restored: tuple[str, ...] = ()
    skipped: tuple[tuple[str, Left], ...] = field(default=())


class UndoLinkChange(
    CommandHandler[EnrichmentUnitOfWork, UndoLinkChangeCommand, UndoLinkOutcome]
):
    """Undo a change to a link, but only where the link is still as the change left it.

    A link the person has changed since, or made again by hand, is theirs and is left
    alone. The undo is itself recorded in the item's history, naming the entry.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, item_types: ItemTypes
    ) -> None:
        super().__init__(uow, guard)
        self._item_types = item_types

    async def _handle(
        self, command: UndoLinkChangeCommand, actor: Actor
    ) -> UndoLinkOutcome:
        """Plan against what is held now, then apply as an undo."""
        scope = self.scope(actor)
        origin = Origin(cause="undo", run_id=command.run_id, undoes=command.entry_id)
        async with self._uow as repos:
            held = await self._held(repos, command, scope)
            if command.action is LinkAction.REMOVED:
                outcome = await self._put_on(repos, command, actor, scope, origin)
            elif held is None:
                outcome = _left()
            elif command.action is LinkAction.ADDED:
                outcome = await self._take_off(repos, command, actor, held, origin)
            else:
                outcome = await self._fields(repos, command, actor, held, origin)
            await self._uow.commit()
        return outcome

    @staticmethod
    async def _held(
        repos: EnrichmentRepos, command: UndoLinkChangeCommand, scope: ContentFilter
    ) -> EnrichmentLink | None:
        """The link the entry is about, or `None` if it has gone."""
        found = await repos.links.list_for_item(command.item_id, scope=scope)
        return next((link for link in found if link.id == command.link_id), None)

    @staticmethod
    async def _take_off(
        repos: EnrichmentRepos,
        command: UndoLinkChangeCommand,
        actor: Actor,
        held: EnrichmentLink,
        origin: Origin,
    ) -> UndoLinkOutcome:
        """Remove a link that was made, if it is still as it was made."""
        _, _, left = put_back(command.changes, link_values(held.state()))
        if left:
            return _left()
        await repos.links.remove(held)
        await record_link(repos, actor, link_history.removed(held, origin))
        return UndoLinkOutcome(reversed=True)

    async def _put_on(
        self,
        repos: EnrichmentRepos,
        command: UndoLinkChangeCommand,
        actor: Actor,
        scope: ContentFilter,
        origin: Origin,
    ) -> UndoLinkOutcome:
        """Make a link that was removed again, unless the item has one by now."""
        named = command.changes.get("provider", {})
        provider = named.get("old")
        if (
            provider is None
            or await self._item_types.of_item(command.item_id, scope=scope) is None
            or await repos.links.get_for_item(command.item_id, provider, scope=scope)
        ):
            return _left()
        values, _, _ = put_back(command.changes, {})
        state = state_of(values)
        link = EnrichmentLink.create(
            actor.id, command.item_id, provider, state.kind, state.external_id, {}
        )
        link.id = command.link_id
        link.restore(state)
        await repos.links.add(link)
        await record_link(repos, actor, link_history.added(link, origin))
        return UndoLinkOutcome(reversed=True)

    @staticmethod
    async def _fields(
        repos: EnrichmentRepos,
        command: UndoLinkChangeCommand,
        actor: Actor,
        held: EnrichmentLink,
        origin: Origin,
    ) -> UndoLinkOutcome:
        """Put back each value of the link that is still as the change left it."""
        before = held.state()
        values, restored, left = put_back(command.changes, link_values(before))
        if restored:
            held.restore(state_of(values))
            await repos.links.save(held)
            await record_link(repos, actor, link_history.updated(before, held, origin))
        return UndoLinkOutcome(
            restored=tuple(restored),
            skipped=tuple((key, Left.CHANGED_SINCE) for key in left),
        )


def _left() -> UndoLinkOutcome:
    """The link, left as it is now."""
    return UndoLinkOutcome(skipped=(("link", Left.CHANGED_SINCE),))
