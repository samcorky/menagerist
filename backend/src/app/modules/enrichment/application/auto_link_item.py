"""Link an item wherever a shared id leaves no doubt which record it is."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.ask_by_ids import Answer, Busy, Target
from app.modules.enrichment.application.match_by_name import link_by_agreement
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.suggest_item_matches import ask_for_item
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.provider import EnrichedRecord

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemValues  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class AutoLinkItemCommand:
    """Request to link an item everywhere that is certain."""

    item_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class LinkedRecord:
    """A link made, so it can be named and taken back."""

    link_id: uuid.UUID
    provider: str
    external_id: str
    title: str
    # Set when it was linked because sources agreed, in words for a person.
    because: str = ""


@dataclass(frozen=True, kw_only=True)
class ItemLinkOutcome:
    """What became of one item: linked, left to pick, or not able to be asked.

    `choose` names the sources holding several candidates; `failed` pairs a source
    with why it could not answer. All three empty means nothing was found. `wait` is
    the seconds to leave before a source that was busy can be tried again.
    """

    item_id: uuid.UUID
    linked: tuple[LinkedRecord, ...] = ()
    choose: tuple[str, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    wait: int | None = None


@dataclass(frozen=True, kw_only=True)
class _Read:
    """A record certain to be the item's, read from its source."""

    target: Target
    title: str
    record: EnrichedRecord


class AutoLinkItem(
    CommandHandler[EnrichmentUnitOfWork, AutoLinkItemCommand, ItemLinkOutcome]
):
    """Link the item at each of its type's sources where exactly one record is found.

    It goes by shared ids alone, as suggestions do. No value on the item changes, and
    a link that exists, or appears while the sources are being asked, is never
    replaced. No transaction is held while a source is asked.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        item_values: ItemValues,
    ) -> None:
        super().__init__(uow, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types
        self._item_values = item_values

    async def _handle(
        self, command: AutoLinkItemCommand, actor: Actor
    ) -> ItemLinkOutcome:
        """Ask by shared id, read each certain record, then save the links."""
        scope = self.scope(actor)
        async with self._uow as repos:
            wanted, answers = await ask_for_item(
                repos,
                self._registry,
                self._settings,
                self._item_types,
                self._item_values,
                command.item_id,
                scope,
            )
        read, choose, failed, wait = await _read_certain(wanted, answers)
        linked = await self._save(command.item_id, read, actor) if read else ()
        agreed = await self._agreed(command.item_id, actor, choose, failed)
        linked = (*linked, *agreed.linked)
        failed = (*failed, *agreed.failed)
        wait = max((w for w in (wait, agreed.wait) if w is not None), default=None)
        logger.debug("item auto linked", item_id=command.item_id, links=len(linked))
        return ItemLinkOutcome(
            item_id=command.item_id,
            linked=linked,
            choose=choose,
            failed=failed,
            wait=wait,
        )

    async def _agreed(
        self,
        item_id: uuid.UUID,
        actor: Actor,
        choose: tuple[str, ...],
        failed: tuple[tuple[str, str], ...],
    ) -> ItemLinkOutcome:
        """Link where sources agree on the item, bar those its ids left in doubt.

        The links by id are saved by then, so a failure here is logged and left: it
        must not lose them from the outcome.
        """
        scope = self.scope(actor)
        try:
            item = await self._item_values.get(item_id, scope=scope)
            if item is None:
                return ItemLinkOutcome(item_id=item_id)
            agreed = await link_by_agreement(
                self._uow,
                self._registry,
                self._settings,
                self._item_types,
                item_id,
                item,
                actor,
                scope,
                skip={*choose, *(source for source, _ in failed)},
            )
        except Exception as error:
            logger.warning(
                "linking by agreement failed",
                item_id=item_id,
                error=type(error).__name__,
            )
            return ItemLinkOutcome(item_id=item_id)
        return ItemLinkOutcome(
            item_id=item_id,
            linked=tuple(
                LinkedRecord(
                    link_id=made.link_id,
                    provider=made.provider,
                    external_id=made.external_id,
                    title=made.title,
                    because=made.because,
                )
                for made in agreed.links
            ),
            failed=agreed.failed,
            wait=agreed.wait,
        )

    async def _save(
        self, item_id: uuid.UUID, read: tuple[_Read, ...], actor: Actor
    ) -> tuple[LinkedRecord, ...]:
        """Link each record read, bar a source linked since it was asked."""
        linked: list[LinkedRecord] = []
        async with self._uow as repos:
            found = await repos.links.list_for_item(item_id, scope=self.scope(actor))
            taken = {link.provider for link in found}
            for entry in read:
                key = entry.target.provider.info.key
                if key in taken:
                    continue
                link = EnrichmentLink.create(
                    actor.id,
                    item_id,
                    key,
                    entry.target.kind,
                    entry.record.external_id,
                    {},
                )
                link.know(entry.record.identifiers)
                if entry.target.provider.info.storage_allowed:
                    link.keep(entry.record)
                await repos.links.add(link)
                await record_link(
                    repos, actor, link_history.added(link, Origin(cause="system"))
                )
                linked.append(
                    LinkedRecord(
                        link_id=link.id,
                        provider=key,
                        external_id=entry.record.external_id,
                        title=entry.title,
                    )
                )
            await self._uow.commit()
        return tuple(linked)


async def _read_certain(
    wanted: list[Target], answers: dict[str, Answer]
) -> tuple[tuple[_Read, ...], tuple[str, ...], tuple[tuple[str, str], ...], int | None]:
    """Read each source's one record; list those to pick from and those that failed."""
    read: list[_Read] = []
    choose: list[str] = []
    failed: list[tuple[str, str]] = []
    waits: list[int] = []
    for target in wanted:
        key = target.provider.info.key
        answer = answers.get(key)
        if isinstance(answer, str):
            failed.append((key, str(answer)))
            if isinstance(answer, Busy):
                waits.append(answer.retry_after or 1)
        elif answer and (len(answer) > 1 or not target.provider.info.finds_for_certain):
            choose.append(key)
        elif answer:
            record = await _fetch(target, answer[0].external_id)
            if isinstance(record, str):
                failed.append((key, str(record)))
                if isinstance(record, Busy):
                    waits.append(record.retry_after or 1)
            else:
                read.append(_Read(target=target, title=answer[0].title, record=record))
    return tuple(read), tuple(choose), tuple(failed), max(waits, default=None)


async def _fetch(target: Target, external_id: str) -> EnrichedRecord | str:
    """The record, or why it could not be read, with the wait if it was busy."""
    try:
        return await target.provider.fetch(target.kind, external_id)
    except ProviderBusyError as exc:
        return Busy(str(exc), exc.retry_after)
    except (NotFoundError, ProviderUnavailableError) as exc:
        return str(exc)
