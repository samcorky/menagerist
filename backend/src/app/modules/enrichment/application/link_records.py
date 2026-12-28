"""Keeping on an item's links, and its type's sources, what an apply did."""

from typing import TYPE_CHECKING

from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.link_history import Origin

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Mapping, Sequence

    from app.modules.enrichment.application.read_all_sources import SourcesRead
    from app.modules.enrichment.domain.provider import EnrichedRecord
    from app.modules.enrichment.domain.type_source import TypeSource
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


async def record_on_link(
    repos: EnrichmentRepos,
    item_id: uuid.UUID,
    source: TypeSource,
    record: EnrichedRecord,
    hashes: Mapping[str, str],
    *,
    previous_id: str,
    actor: Actor,
    scope: ContentFilter,
    given: Mapping[str, Sequence[str]] | None = None,
    placed: Mapping[str, str] | None = None,
    own: Collection[str] = (),
    origin: Origin = Origin(),
) -> None:
    """Keep the digests, and any list entries given, on the item's link to a source.

    `previous_id` is the id the record was asked for by. `placed` is where the
    source's fields went; those that went to one of the item's `own` fields are kept
    on the link. The change goes in the item's history, as from `origin`.
    """
    link = await repos.links.get_for_item(item_id, source.provider, scope=scope)
    if link is None:
        made = EnrichmentLink.create(
            actor.id,
            item_id,
            source.provider,
            source.kind,
            record.external_id,
            hashes,
        )
        made.know(record.identifiers)
        made.see_picture(record.image)
        made.remember(given or {})
        made.place(placed or {}, own=own)
        made.attribute(placed or {})
        await repos.links.add(made)
        await record_link(repos, actor, link_history.added(made, origin))
        return
    before = link.state()
    link.record_apply(source.kind, record.external_id, hashes, previous_id=previous_id)
    link.know(record.identifiers)
    link.see_picture(record.image)
    link.remember(given or {})
    link.place(placed or {}, own=own)
    link.attribute(placed or {})
    await repos.links.save(link)
    await record_link(repos, actor, link_history.updated(before, link, origin))


async def keep_fetched(
    repos: EnrichmentRepos,
    item_id: uuid.UUID,
    found: SourcesRead,
    *,
    scope: ContentFilter,
) -> None:
    """Keep on each of the item's matches the record its source just gave.

    A match whose source was not read is left as it is. Only a match to the record
    that was read keeps it, and only when it is newer than the one kept; it is not
    part of the link's history.
    """
    fetched = {read.source.provider: read.fetched for read in found.read}
    for link in await repos.links.list_for_item(item_id, scope=scope):
        if (record := fetched.get(link.provider)) is not None:
            link.keep(record)
            await repos.links.save(link)


async def remember_mappings(
    repos: EnrichmentRepos,
    type_id: uuid.UUID,
    mappings: Mapping[str, Mapping[str, str]],
    *,
    own: Collection[str],
    actor: Actor,
    scope: ContentFilter,
) -> None:
    """Remember, on a type's sources, where each source's fields went.

    A field of the item's `own` is left out: that choice is kept on the item's link.
    """
    sources = await repos.type_sources.list_for_type(type_id, scope=scope)
    for source in sources:
        if source.provider in mappings:
            chosen = mappings[source.provider]
            source.remap({k: v for k, v in chosen.items() if v not in own})
    await repos.type_sources.replace_for_type(type_id, sources, owner_id=actor.id)
