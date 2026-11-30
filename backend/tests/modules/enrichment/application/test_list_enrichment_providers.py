import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.list_enrichment_providers import (
    ListEnrichmentProviders,
    ListEnrichmentProvidersQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.shared_kernel.access import Requires
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))


def _use_case(
    enabled: list[str],
    films: InMemoryEnrichmentProvider,
    books: InMemoryEnrichmentProvider,
    guard: InMemoryAccessGuard | None = None,
) -> ListEnrichmentProviders:
    return ListEnrichmentProviders(
        guard or InMemoryAccessGuard(),
        ProviderRegistry([films, books]),
        InMemoryProviderSettings(enabled),
    )


def test_it_needs_the_provider_read_permission() -> None:
    """Listing what is turned on is gated by its own permission."""
    assert ListEnrichmentProviders.access == Requires(
        EnrichmentPermission.PROVIDER_READ
    )


async def test_a_new_install_lists_nothing(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """With nothing turned on there is nothing to offer."""
    assert (
        await _use_case([], films, books).handle(ListEnrichmentProvidersQuery(), ALICE)
        == []
    )


async def test_it_lists_only_what_is_turned_on(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A provider that is off is not offered, however many are installed."""
    listed = await _use_case(["books"], films, books).handle(
        ListEnrichmentProvidersQuery(), ALICE
    )

    assert [(p.key, p.label) for p in listed] == [("books", "Book database")]


async def test_it_is_refused_without_the_permission(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The access check runs first."""
    use_case = _use_case(["books"], films, books, InMemoryAccessGuard(deny=True))

    with pytest.raises(ForbiddenError):
        await use_case.handle(ListEnrichmentProvidersQuery(), ALICE)
