import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.errors import (
    ProviderDisabledError,
    UnknownProviderError,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.modules.enrichment.ports.provider_settings import ProviderSettings


# The key names the settings group `enrichment_<key>`, so it is a variable name.
_KEY: Final = re.compile(r"[a-z][a-z0-9_]{0,63}")


class ProviderRegistry:
    """The providers this server has, and which of them are turned on.

    A provider is only reachable through `require_enabled` or `enabled`, so one an
    administrator has not opted into is never asked anything.
    """

    def __init__(self, providers: Iterable[EnrichmentProvider]) -> None:
        """Index `providers` by key; two with the same key is a wiring mistake."""
        self._providers: dict[str, EnrichmentProvider] = {}
        for provider in providers:
            key = provider.info.key
            if not _KEY.fullmatch(key):
                msg = f"An enrichment provider key is lower snake case, not {key!r}."
                raise ValueError(msg)
            if key in self._providers:
                msg = f"Two enrichment providers are called {key!r}."
                raise ValueError(msg)
            self._providers[key] = provider

    def all(self) -> list[EnrichmentProvider]:
        """Return every provider, turned on or not, ordered by key."""
        return [self._providers[key] for key in sorted(self._providers)]

    def get(self, key: str) -> EnrichmentProvider:
        """Return the provider with `key`.

        Raises:
            UnknownProviderError: If there is none.
        """
        found = self._providers.get(key)
        if found is None:
            msg = f"There is no enrichment source called '{key}'."
            raise UnknownProviderError(msg)
        return found

    async def enabled(self, settings: ProviderSettings) -> list[EnrichmentProvider]:
        """Return the providers an administrator has turned on, ordered by key."""
        return [p for p in self.all() if await settings.is_enabled(p.info.key)]

    async def require_enabled(
        self, settings: ProviderSettings, key: str
    ) -> EnrichmentProvider:
        """Return the provider with `key`, if it is turned on.

        Raises:
            UnknownProviderError: If there is no such provider.
            ProviderDisabledError: If there is, but it is not turned on.
        """
        provider = self.get(key)
        if not await settings.is_enabled(key):
            msg = f"The enrichment source '{key}' is not turned on."
            raise ProviderDisabledError(msg)
        return provider
