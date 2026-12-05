"""Keeping on an item's links, and its type's sources, what an apply did."""

from typing import TYPE_CHECKING

from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.undo import LinkState

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping, Sequence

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
) -> LinkState | None:
    """Keep the digests, and any list entries given, on the item's link to a source.

    `previous_id` is the id the record was asked for by. Returns the link as it was
    before, or `None` if this made it.
    """
    link = await repos.links.get_for_item(item_id, source.provider, scope=scope)
    before = (
        None
        if link is None
        else LinkState(
            kind=link.kind,
            external_id=link.external_id,
            fields=dict(link.fields),
            fetched_at=link.fetched_at,
            identifiers=link.identifiers,
            given=dict(link.given),
        )
    )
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
        made.remember(given or {})
        await repos.links.add(made)
    else:
        link.record_apply(
            source.kind, record.external_id, hashes, previous_id=previous_id
        )
        link.know(record.identifiers)
        link.remember(given or {})
        await repos.links.save(link)
    return before


async def remember_mappings(
    repos: EnrichmentRepos,
    type_id: uuid.UUID,
    mappings: Mapping[str, Mapping[str, str]],
    *,
    actor: Actor,
    scope: ContentFilter,
) -> None:
    """Remember, on a type's sources, where each source's fields went."""
    sources = await repos.type_sources.list_for_type(type_id, scope=scope)
    for source in sources:
        if source.provider in mappings:
            source.remap(mappings[source.provider])
    await repos.type_sources.replace_for_type(type_id, sources, owner_id=actor.id)
