import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import TypeSourceView, view_of
from app.modules.enrichment.domain.errors import (
    TypeNotFoundError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.type_source import TypeSource

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

# Every item has these, so a mapping may send a source's field to any of them.
CORE_FIELDS = frozenset({"name", "description", "tags"})


@dataclass(kw_only=True)
class SourceChoice:
    """One source chosen for a type: where to look, the kind of record, the mapping."""

    provider: str
    kind: str
    mapping: dict[str, str] = field(default_factory=dict)
    field_rank: dict[str, int] = field(default_factory=dict)


@dataclass(kw_only=True)
class SetTypeSourcesCommand:
    """Request to make `sources` the whole list a type is enriched from, in order."""

    type_id: uuid.UUID
    sources: list[SourceChoice]


class SetTypeSources(
    CommandHandler[EnrichmentUnitOfWork, SetTypeSourcesCommand, list[TypeSourceView]]
):
    """Choose which sources enrich an item type, replacing what it had.

    A source an administrator has since turned off is still accepted and kept: it is
    offered again when the switch comes back on.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(uow, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, command: SetTypeSourcesCommand, actor: Actor
    ) -> list[TypeSourceView]:
        """Validate every choice, then replace the type sources and commit."""
        type_ref = await self._item_types.get(command.type_id, scope=self.scope(actor))
        if type_ref is None:
            raise TypeNotFoundError(f"Item type {command.type_id} not found")
        sources: list[TypeSource] = []
        for place, choice in enumerate(command.sources):
            provider = self._registry.get(choice.provider)
            if provider.info.kind(choice.kind) is None:
                msg = f"'{provider.info.label}' does not search '{choice.kind}'."
                raise UnknownRecordKindError(msg)
            allowed = type_ref.field_keys | CORE_FIELDS
            unknown = sorted(set(choice.mapping.values()) - allowed)
            if unknown:
                msg = f"The type has no field called '{unknown[0]}'."
                raise ValidationError(msg)
            ranked = sorted(set(choice.field_rank) - allowed)
            if ranked:
                msg = f"The type has no field called '{ranked[0]}'."
                raise ValidationError(msg)
            sources.append(
                TypeSource.create(
                    actor.id,
                    type_ref.id,
                    choice.provider,
                    choice.kind,
                    choice.mapping,
                    position=place,
                    field_rank=choice.field_rank,
                )
            )
        async with self._uow as repos:
            await repos.type_sources.replace_for_type(
                type_ref.id, sources, owner_id=actor.id
            )
            await self._uow.commit()
        logger.debug("type sources set", type_id=type_ref.id, count=len(sources))
        return [await view_of(s, self._registry, self._settings) for s in sources]
