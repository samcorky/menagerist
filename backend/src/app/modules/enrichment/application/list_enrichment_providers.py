from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import ProviderInfo
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ListEnrichmentProvidersQuery:
    """Request to list the outside sources an administrator has turned on."""


class ListEnrichmentProviders(
    UseCase[ListEnrichmentProvidersQuery, list["ProviderInfo"]]
):
    """List the providers that are turned on, for the item type editor to offer."""

    access: ClassVar[Access] = Requires(EnrichmentPermission.PROVIDER_READ)

    def __init__(
        self,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
    ) -> None:
        """Initialise with the access guard, the registry and the opt-in settings."""
        self._guard = guard
        self._registry = registry
        self._settings = settings

    async def _handle(
        self, request: ListEnrichmentProvidersQuery, actor: Actor
    ) -> list[ProviderInfo]:
        """Return what each enabled provider is called and can search."""
        return [p.info for p in await self._registry.enabled(self._settings)]
