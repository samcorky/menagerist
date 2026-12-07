from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import ProviderImage
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetCandidateImageQuery:
    """Request for the picture a search result offered."""

    provider: str
    ref: str
    # The source's larger version, to look at: still shown live, never kept.
    large: bool = False


class GetCandidateImage(UseCase[GetCandidateImageQuery, "ProviderImage"]):
    """Fetch the picture of a search result from its source, to show while choosing.

    The source must be turned on. The picture is passed on as it is and never kept, so
    nothing a source sends outlasts the person looking at it.
    """

    access: ClassVar[Access] = Requires(EnrichmentPermission.SOURCE_READ)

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
        self, request: GetCandidateImageQuery, actor: Actor
    ) -> ProviderImage:
        """Return the picture, or raise if the source is off or has none."""
        provider = await self._registry.require_enabled(
            self._settings, request.provider
        )
        if request.large:
            return await provider.large_image(request.ref)
        return await provider.image(request.ref)
