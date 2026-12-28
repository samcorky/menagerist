"""Matching an item at the sources it is not matched to yet, by its name."""

import asyncio
import uuid
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import structlog

from app.modules.enrichment.application.ask_by_ids import Busy
from app.modules.enrichment.application.candidate_identifiers import with_identifiers
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.item_identifiers import identifiers_in
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.name_match import (
    agreeing,
    certain_by_name,
    contradicts,
    id_words,
    same_name,
    year_of,
)
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from collections.abc import Collection

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.unit_of_work import (
        EnrichmentRepos,
        EnrichmentUnitOfWork,
    )
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

# A name is only searched as far as the sources themselves read it.
_MAX_NAME = 200


@dataclass(frozen=True, kw_only=True)
class _Ask:
    provider: EnrichmentProvider
    kind: str


@dataclass(frozen=True, kw_only=True)
class AgreedLink:
    """A link made because sources agreed, and in what words."""

    link_id: uuid.UUID
    provider: str
    external_id: str
    title: str
    because: str


async def link_by_name(
    uow: EnrichmentUnitOfWork,
    registry: ProviderRegistry,
    settings: ProviderSettings,
    item_types: ItemTypes,
    item_id: uuid.UUID,
    item: ItemSnapshot,
    actor: Actor,
    scope: ContentFilter,
) -> int:
    """Link the item at each source where a search finds surely the one record.

    A source already matched is left alone, and a record the person ruled out is never
    chosen. The ids of the best few results are read, so one sharing an id with the
    item's matches is chosen, and one stating a different id is not. A source that
    is busy, unavailable or finds nothing sure is skipped, and the number of links
    made is returned.
    """
    name = item.name.strip()[:_MAX_NAME]
    if not name:
        return 0
    async with uow as repos:
        typed = await item_types.of_item(item_id, scope=scope)
        if typed is None:
            raise ItemNotFoundError(f"Item {item_id} not found")
        if typed.type is None:
            return 0
        links = await repos.links.list_for_item(item_id, scope=scope)
        sources = await own_or_inherited(repos, typed.type, scope)
        ruled_out = {
            (r.provider, r.external_id)
            for r in await repos.rejections.list_for_item(item_id, scope=scope)
        }
    enabled = {p.info.key: p for p in await registry.enabled(settings)}
    linked = {link.provider for link in links}
    asks = [
        _Ask(provider=enabled[source.provider], kind=source.kind)
        for source in sources
        if source.provider in enabled
        and source.provider not in linked
        and enabled[source.provider].info.kind(source.kind)
    ]
    if not asks:
        return 0
    known = {identifier for link in links for identifier in link.identifiers}
    year = year_of(item.attributes, item.fields)
    found = await asyncio.gather(
        *(_search(ask, name, ruled_out, known) for ask in asks)
    )
    sure = [
        (ask, hit)
        for ask, candidates in zip(asks, found, strict=True)
        if (hit := certain_by_name(candidates, name, year, known)) is not None
    ]
    if not sure:
        return 0
    async with uow as repos:
        taken = {
            link.provider
            for link in await repos.links.list_for_item(item_id, scope=scope)
        }
        made = 0
        for ask, hit in sure:
            if ask.provider.info.key in taken:
                continue
            link = EnrichmentLink.create(
                actor.id, item_id, ask.provider.info.key, ask.kind, hit.external_id, {}
            )
            link.know(hit.identifiers)
            await repos.links.add(link)
            await record_link(
                repos, actor, link_history.added(link, Origin(cause="system"))
            )
            made += 1
        await uow.commit()
    logger.debug("item linked by name", item_id=item_id, links=made)
    return made


async def _search(
    ask: _Ask, name: str, ruled_out: set[tuple[str, str]], known: set[str]
) -> list[Candidate]:
    """What the source finds for the name, with the best few's ids read.

    Records the person ruled out are left out. Nothing is found if the source cannot
    be asked now.
    """
    try:
        found = await ask.provider.search(ask.kind, name)
    except ProviderBusyError, ProviderUnavailableError:
        return []
    key = ask.provider.info.key
    kept = [c for c in found if (key, c.external_id) not in ruled_out]
    return await with_identifiers(ask.provider, ask.kind, kept, known)


@dataclass(frozen=True, kw_only=True)
class AgreementOutcome:
    """The links agreement made, and the sources that could not be asked, with why.

    `wait` is the longest a busy source asked to be left before it is asked again.
    """

    links: tuple[AgreedLink, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    wait: int | None = None


async def link_by_agreement(
    uow: EnrichmentUnitOfWork,
    registry: ProviderRegistry,
    settings: ProviderSettings,
    item_types: ItemTypes,
    item_id: uuid.UUID,
    item: ItemSnapshot,
    actor: Actor,
    scope: ContentFilter,
    *,
    skip: Collection[str] = (),
) -> AgreementOutcome:
    """Link the item where two or more sources agree on who it is (#1782).

    Each source the item is not matched to, bar those in `skip`, is searched for the
    item's name, and a lone result named as the item has its record read for the ids
    it states. When those results agree (see `agreeing`), the item is linked at each
    of them. A result contradicting an id the item's matches or fields hold is not
    counted, nor is a record the person ruled out. If, while the sources were asked,
    one of them was linked or one of the records ruled out, nothing is linked.
    """
    name = item.name.strip()[:_MAX_NAME]
    if not name:
        return AgreementOutcome()
    async with uow as repos:
        typed = await item_types.of_item(item_id, scope=scope)
        if typed is None or typed.type is None:
            return AgreementOutcome()
        links = await repos.links.list_for_item(item_id, scope=scope)
        sources = await own_or_inherited(repos, typed.type, scope)
        ruled_out = await _ruled_out(repos, item_id, scope)
    enabled = {p.info.key: p for p in await registry.enabled(settings)}
    linked = {link.provider for link in links}
    asks = [
        _Ask(provider=enabled[source.provider], kind=source.kind)
        for source in sources
        if source.provider in enabled
        and source.provider not in linked
        and source.provider not in skip
        and enabled[source.provider].info.kind(source.kind)
    ]
    if len(asks) < 2:
        return AgreementOutcome()
    known = {identifier for link in links for identifier in link.identifiers}
    known.update(identifiers_in(item))
    answers = await asyncio.gather(*(_named(ask, name, ruled_out) for ask in asks))
    failed = tuple(
        (ask.provider.info.key, str(answer))
        for ask, answer in zip(asks, answers, strict=True)
        if isinstance(answer, str)
    )
    waits = [a.retry_after or 1 for a in answers if isinstance(a, Busy)]
    wait = max(waits, default=None)
    agreement = agreeing(
        name,
        {
            ask.provider.info.key: [c for c in answer if not contradicts(c, known)]
            for ask, answer in zip(asks, answers, strict=True)
            if not isinstance(answer, str)
        },
    )
    if agreement is None:
        return AgreementOutcome(failed=failed, wait=wait)
    labels = {ask.provider.info.key: ask.provider.info.label for ask in asks}
    agreed = [labels[source] for source in agreement.candidates]
    who = f"{', '.join(agreed[:-1])} and {agreed[-1]}"
    because = f"{who} agree: {id_words(agreement.identifier)}"
    kinds = {ask.provider.info.key: ask.kind for ask in asks}
    made: list[AgreedLink] = []
    async with uow as repos:
        taken = {
            link.provider
            for link in await repos.links.list_for_item(item_id, scope=scope)
        }
        now_ruled_out = await _ruled_out(repos, item_id, scope)
        if any(
            source in taken or (source, hit.external_id) in now_ruled_out
            for source, hit in agreement.candidates.items()
        ):
            # The agreement rested on a source the person has since decided about.
            return AgreementOutcome(failed=failed, wait=wait)
        for source, hit in agreement.candidates.items():
            link = EnrichmentLink.create(
                actor.id, item_id, source, kinds[source], hit.external_id, {}
            )
            link.know(hit.identifiers)
            await repos.links.add(link)
            await record_link(
                repos, actor, link_history.added(link, Origin(cause="system"))
            )
            made.append(
                AgreedLink(
                    link_id=link.id,
                    provider=source,
                    external_id=hit.external_id,
                    title=hit.title,
                    because=because,
                )
            )
        await uow.commit()
    logger.debug("item linked by agreement", item_id=item_id, links=len(made))
    return AgreementOutcome(links=tuple(made), failed=failed, wait=wait)


async def _ruled_out(
    repos: EnrichmentRepos, item_id: uuid.UUID, scope: ContentFilter
) -> set[tuple[str, str]]:
    return {
        (r.provider, r.external_id)
        for r in await repos.rejections.list_for_item(item_id, scope=scope)
    }


async def _named(
    ask: _Ask, name: str, ruled_out: set[tuple[str, str]]
) -> list[Candidate] | str:
    """What the source finds for the name, or why it could not be asked.

    A lone result named as the item has its record read, so every id it states is
    known, not only those the search gave.
    """
    key = ask.provider.info.key
    try:
        found = await ask.provider.search(ask.kind, name)
        kept = [c for c in found if (key, c.external_id) not in ruled_out]
        if len(kept) != 1 or not same_name(kept[0].title, name):
            return kept
        record = await ask.provider.fetch(ask.kind, kept[0].external_id)
    except ProviderBusyError as exc:
        return Busy(str(exc), exc.retry_after)
    except (NotFoundError, ProviderUnavailableError) as exc:
        return str(exc)
    ids = tuple(dict.fromkeys((*kept[0].identifiers, *record.identifiers)))
    return [replace(kept[0], identifiers=ids)]
