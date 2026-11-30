"""What an item type's sources are, shown to a person: shared by the reads."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.errors import UnknownProviderError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.type_source import TypeSource
    from app.modules.enrichment.ports.item_types import TypeRef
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
        )
    kind = provider.info.kind(source.kind)
    return TypeSourceView(
        provider=source.provider,
        provider_label=provider.info.label,
        kind=source.kind,
        kind_label=kind.label if kind else source.kind,
        mapping=dict(source.mapping),
        enabled=await settings.is_enabled(source.provider),
    )
