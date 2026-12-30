from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.catalogue.application.permissions import CataloguePermission
from app.modules.catalogue.domain.entry import CatalogueEntry
from app.modules.catalogue.ports.entry_catalogue import EntryCatalogue  # noqa: TC001
from app.modules.transfer.application.extras import BundleExtras
from app.modules.transfer.application.pipeline import plan_bundle
from app.modules.transfer.domain.plan import ClashPolicy, PlanAction
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.transfer.ports.targets import (
        CollectionTarget,
        GraphTarget,
        PresetTarget,
    )
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ListCatalogueEntriesQuery:
    """Request to list the shipped entries with what the person already has."""


@dataclass(kw_only=True, frozen=True, eq=False)
class EntryStatus:
    """An entry, and how much of it the person already has."""

    entry: CatalogueEntry
    present: int
    total: int

    @property
    def installed(self) -> bool:
        """Whether everything the entry holds is already there."""
        return self.present == self.total


def catalogue_extras(collections: CollectionTarget) -> BundleExtras:
    """How an entry's collections are planned: one whose name is in use is kept."""
    return BundleExtras(collections=collections, skip_named_collections=True)


async def count_present(
    entry: CatalogueEntry,
    presets: PresetTarget,
    graph: GraphTarget,
    collections: CollectionTarget,
) -> EntryStatus:
    """Count how many of the entry's presets, types or collections the person has."""
    plan = await plan_bundle(
        entry.bundle(),
        presets,
        graph,
        clash=ClashPolicy.SKIP,
        extras=catalogue_extras(collections),
    )
    present = len(plan.with_action(PlanAction.UNCHANGED))
    return EntryStatus(entry=entry, present=present, total=len(plan.entities))


class ListCatalogueEntries(UseCase[ListCatalogueEntriesQuery, list[EntryStatus]]):
    """List every entry, with whether the person has already installed it."""

    access: ClassVar[Access] = Requires(CataloguePermission.ENTRY_READ)

    def __init__(
        self,
        guard: AccessGuard,
        catalogue: EntryCatalogue,
        presets: PresetTarget,
        graph: GraphTarget,
        collections: CollectionTarget,
    ) -> None:
        """Initialise with the access guard, the catalogue and the three targets."""
        self._guard = guard
        self._catalogue = catalogue
        self._presets = presets
        self._graph = graph
        self._collections = collections

    async def _handle(
        self, request: ListCatalogueEntriesQuery, actor: Actor
    ) -> list[EntryStatus]:
        """Return one status per entry; nothing is created."""
        return [
            await count_present(entry, self._presets, self._graph, self._collections)
            for entry in await self._catalogue.list_entries()
        ]
