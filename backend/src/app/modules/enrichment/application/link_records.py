"""Keeping on an item's links, and its type's sources, what an apply did."""

from typing import TYPE_CHECKING

from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.undo import LinkState

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Mapping, Sequence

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
) -> LinkState | None:
    """Keep the digests, and any list entries given, on the item's link to a source.

    `previous_id` is the id the record was asked for by. `placed` is where the
    source's fields went; those that went to one of the item's `own` fields are kept
    on the link. Returns the link as it was before, or `None` if this made it.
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
            image=link.image,
            given=dict(link.given),
            own_mapping=dict(link.own_mapping),
            targets=dict(link.targets),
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
        made.see_picture(record.image)
        made.remember(given or {})
        made.place(placed or {}, own=own)
        made.attribute(placed or {})
        await repos.links.add(made)
    else:
        link.record_apply(
            source.kind, record.external_id, hashes, previous_id=previous_id
        )
        link.know(record.identifiers)
        link.see_picture(record.image)
        link.remember(given or {})
        link.place(placed or {}, own=own)
        link.attribute(placed or {})
        await repos.links.save(link)
    return before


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
