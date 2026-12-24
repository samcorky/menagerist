"""Matching an item at the sources it is not matched to yet, by its name."""

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog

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
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.name_match import certain_by_name, year_of
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

# A name is only searched as far as the sources themselves read it.
_MAX_NAME = 200


@dataclass(frozen=True, kw_only=True)
class _Ask:
    provider: EnrichmentProvider
    kind: str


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
