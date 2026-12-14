"""Adapter that lets the examples module give item types their sources."""

from typing import TYPE_CHECKING, Annotated

import structlog
from fastapi import Depends

from app.modules.enrichment.adapters.api.dependencies import (
    get_get_type_sources_use_case,
    get_set_type_sources_use_case,
)
from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_provider_registry,
)
from app.modules.enrichment.application.get_type_sources import (
    GetTypeSources,
    GetTypeSourcesQuery,
)
from app.modules.enrichment.application.registry import ProviderRegistry  # noqa: TC001
from app.modules.enrichment.application.set_type_sources import (
    SetTypeSources,
    SetTypeSourcesCommand,
    SourceChoice,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.modules.examples.domain.pack import PackSource
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


class TypeSourcePackTarget:
    """`TypeSourceTarget` over enrichment's own use cases, so its rules apply."""

    def __init__(
        self,
        current: GetTypeSources,
        replace: SetTypeSources,
        registry: ProviderRegistry,
    ) -> None:
        """Read with `current`, write with `replace`; `registry` says what exists."""
        self._current = current
        self._replace = replace
        self._registry = registry

    async def add(
        self, type_id: uuid.UUID, sources: Sequence[PackSource], actor: Actor
    ) -> None:
        """Give the type the sources this server has, unless it already has some."""
        known = {p.info.key: p.info for p in self._registry.all()}
        choices = [
            SourceChoice(provider=s.provider, kind=s.kind, mapping=dict(s.mapping))
            for s in sources
            if s.provider in known and known[s.provider].kind(s.kind) is not None
        ]
        if not choices:
            return
        try:
            if await self._current.handle(GetTypeSourcesQuery(type_id=type_id), actor):
                return
            await self._replace.handle(
                SetTypeSourcesCommand(type_id=type_id, sources=choices), actor
            )
        except Exception:
            # The pack is installed by now; a person can still choose the sources.
            logger.warning(
                "example pack sources not set", type_id=type_id, exc_info=True
            )


def get_type_source_pack_target(
    current: Annotated[GetTypeSources, Depends(get_get_type_sources_use_case)],
    replace: Annotated[SetTypeSources, Depends(get_set_type_sources_use_case)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> TypeSourcePackTarget:
    """Provide the target for a request."""
    return TypeSourcePackTarget(current, replace, registry)
