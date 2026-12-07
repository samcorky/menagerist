from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.provider import ProviderInfo
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.kept_pictures import KeptPictureSources
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ListSourceCreditsQuery:
    """Request for the sources that are owed a credit."""


@dataclass(frozen=True, kw_only=True)
class SourceCredit:
    """A source to credit; `turned_off` when it is credited for kept files only."""

    info: ProviderInfo
    turned_off: bool


class ListSourceCredits(UseCase[ListSourceCreditsQuery, list[SourceCredit]]):
    """List the sources whose credit is to be shown.

    Those turned on, and those turned off while a picture kept from them still exists.
    A source's credit belongs with what it supplied, so switching it off does not take
    the credit from files already kept. A source that asks for no credit is never
    listed.
    """

    access: ClassVar[Access] = Requires(EnrichmentPermission.PROVIDER_READ)

    def __init__(
        self,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        kept: KeptPictureSources,
    ) -> None:
        """Initialise with the guard, the registry, the settings and the kept files."""
        self._guard = guard
        self._registry = registry
        self._settings = settings
        self._kept = kept

    async def _handle(
        self, request: ListSourceCreditsQuery, actor: Actor
    ) -> list[SourceCredit]:
        """Return each source owed a credit, in the registry's order."""
        on = {p.info.key for p in await self._registry.enabled(self._settings)}
        kept = await self._kept.providers()
        return [
            SourceCredit(info=p.info, turned_off=p.info.key not in on)
            for p in self._registry.all()
            if p.info.attribution and (p.info.key in on or p.info.key in kept)
        ]
