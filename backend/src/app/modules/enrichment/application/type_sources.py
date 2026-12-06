"""What an item type's sources are, shown to a person: shared by the reads."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    SourceNotUsedError,
    UnknownProviderError,
)

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.type_source import TypeSource
    from app.modules.enrichment.ports.item_types import ItemTypes, TypeRef
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class TypeSourceView:
    """A type source with the names a person reads, and whether it is on."""

    provider: str
    provider_label: str
    kind: str
    kind_label: str
    mapping: dict[str, str]
    enabled: bool
    field_rank: dict[str, int]


async def own_or_inherited(
    repos: EnrichmentRepos, type_ref: TypeRef, scope: ContentFilter
) -> list[TypeSource]:
    """Return the type's own sources, or its parent's when it has none.

    A type that sets its own list never merges with its parent's, as colour and icon
    follow the parent until the type sets its own.
    """
    own = await repos.type_sources.list_for_type(type_ref.id, scope=scope)
    if own or type_ref.parent_id is None:
        return own
    return await repos.type_sources.list_for_type(type_ref.parent_id, scope=scope)


async def view_of(
    source: TypeSource, registry: ProviderRegistry, settings: ProviderSettings
) -> TypeSourceView:
    """Name `source` for a person; a provider this server no longer has is off."""
    try:
        provider = registry.get(source.provider)
    except UnknownProviderError:
        return TypeSourceView(
            provider=source.provider,
            provider_label=source.provider,
            kind=source.kind,
            kind_label=source.kind,
            mapping=dict(source.mapping),
            enabled=False,
            field_rank=dict(source.field_rank),
        )
    kind = provider.info.kind(source.kind)
    return TypeSourceView(
        provider=source.provider,
        provider_label=provider.info.label,
        kind=source.kind,
        kind_label=kind.label if kind else source.kind,
        mapping=dict(source.mapping),
        enabled=await settings.is_enabled(source.provider),
        field_rank=dict(source.field_rank),
    )


async def source_for_item(
    repos: EnrichmentRepos,
    item_types: ItemTypes,
    item_id: uuid.UUID,
    provider_key: str,
    scope: ContentFilter,
) -> TypeSource:
    """Return the source `item_id`'s type uses at `provider_key`.

    Raises:
        ItemNotFoundError: If the item cannot be seen.
        SourceNotUsedError: If the item type is not set up for that source.
    """
    item = await item_types.of_item(item_id, scope=scope)
    if item is None:
        raise ItemNotFoundError(f"Item {item_id} not found")
    sources = (
        [] if item.type is None else await own_or_inherited(repos, item.type, scope)
    )
    for source in sources:
        if source.provider == provider_key:
            return source
    msg = f"This item is not set up to be enriched from '{provider_key}'."
    raise SourceNotUsedError(msg)


async def kind_for_item(
    repos: EnrichmentRepos,
    item_types: ItemTypes,
    item_id: uuid.UUID,
    provider_key: str,
    scope: ContentFilter,
) -> str:
    """Return the kind of record to search for `item_id` at `provider_key`."""
    source = await source_for_item(repos, item_types, item_id, provider_key, scope)
    return source.kind
