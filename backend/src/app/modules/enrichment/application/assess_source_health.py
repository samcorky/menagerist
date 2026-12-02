from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.domain.source_health import SourceHealth
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.source_health_log import SourceHealthLog
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class AssessSourceHealthQuery:
    """Request for how each source this server has is doing."""


@dataclass(frozen=True, kw_only=True)
class SourceStatus:
    """One source as the Status page shows it.

    `key_missing` is true only for a source that needs a key, is turned on and has
    none, which can never work. The key itself is never part of this.
    """

    key: str
    label: str
    enabled: bool
    key_missing: bool
    health: SourceHealth


class AssessSourceHealth(UseCase[AssessSourceHealthQuery, list[SourceStatus]]):
    """Report every source, on or off, with the outcomes of its recent calls.

    Passive: it reads what real lookups recorded and never asks a source anything,
    so looking at the Status page sends no traffic and spends no rate.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        health: SourceHealthLog,
    ) -> None:
        """Initialise with the registry, the opt-in settings and the outcome log."""
        self._guard = guard
        self._registry = registry
        self._settings = settings
        self._health = health

    async def _handle(
        self, request: AssessSourceHealthQuery, actor: Actor
    ) -> list[SourceStatus]:
        """Return each source in key order."""
        statuses = []
        for provider in self._registry.all():
            info = provider.info
            enabled = await self._settings.is_enabled(info.key)
            statuses.append(
                SourceStatus(
                    key=info.key,
                    label=info.label,
                    enabled=enabled,
                    key_missing=enabled
                    and info.needs_api_key
                    and not provider.has_api_key,
                    health=await self._health.read(info.key),
                )
            )
        return statuses
