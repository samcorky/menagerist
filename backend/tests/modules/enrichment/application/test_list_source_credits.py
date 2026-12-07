"""ListSourceCredits: who to credit, a source that is off but has kept files too."""

import uuid

import pytest

from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.list_source_credits import (
    ListSourceCredits,
    ListSourceCreditsQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.shared_kernel.access import Requires
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))


class _Kept:
    def __init__(self, *keys: str) -> None:
        self._keys = frozenset(keys)

    async def providers(self) -> frozenset[str]:
        return self._keys


def _provider(key: str, attribution: str | None) -> InMemoryEnrichmentProvider:
    return InMemoryEnrichmentProvider(
        ProviderInfo(
            key=key,
            label=key.title(),
            kinds=(RecordKind(key="thing", label="Things"),),
            attribution=attribution,
            website=f"https://{key}.example",
        ),
        {"thing": {}},
    )


def _use_case(
    enabled: list[str], kept: _Kept, *, guard: InMemoryAccessGuard | None = None
) -> ListSourceCredits:
    registry = ProviderRegistry(
        [
            _provider("films", "Film data from Films."),
            _provider("books", "Book data from Books."),
            _provider("plain", None),
        ]
    )
    return ListSourceCredits(
        guard or InMemoryAccessGuard(),
        registry,
        InMemoryProviderSettings(enabled),
        kept,
    )


async def test_a_source_that_is_on_is_credited() -> None:
    """The credit is what it asks for, and it is not marked as turned off."""
    credits = await _use_case(["films"], _Kept()).handle(
        ListSourceCreditsQuery(), ALICE
    )

    assert [(c.info.key, c.turned_off) for c in credits] == [("films", False)]
    assert credits[0].info.attribution == "Film data from Films."


async def test_a_source_that_is_off_is_still_credited_while_files_are_kept() -> None:
    """Turning a source off does not take its credit away from what it supplied."""
    credits = await _use_case(["films"], _Kept("books")).handle(
        ListSourceCreditsQuery(), ALICE
    )

    # In the registry's order, which is by key.
    assert [(c.info.key, c.turned_off) for c in credits] == [
        ("books", True),
        ("films", False),
    ]


async def test_a_source_that_is_off_and_has_nothing_kept_is_not_credited() -> None:
    """With no files kept from it, there is nothing to credit."""
    credits = await _use_case([], _Kept()).handle(ListSourceCreditsQuery(), ALICE)

    assert credits == []


async def test_a_source_that_asks_for_no_credit_is_never_listed() -> None:
    """A source with no credit text has nothing to show, on or off, kept or not."""
    credits = await _use_case(["plain"], _Kept("plain")).handle(
        ListSourceCreditsQuery(), ALICE
    )

    assert credits == []


async def test_a_kept_file_from_a_source_that_no_longer_exists_is_ignored() -> None:
    """A key the server does not know cannot be credited; it is skipped."""
    credits = await _use_case([], _Kept("gone")).handle(ListSourceCreditsQuery(), ALICE)

    assert credits == []


async def test_listing_credits_needs_the_permission_to_read_sources() -> None:
    """Refused without it."""
    use_case = _use_case([], _Kept(), guard=InMemoryAccessGuard(deny=True))

    with pytest.raises(ForbiddenError):
        await use_case.handle(ListSourceCreditsQuery(), ALICE)
    assert ListSourceCredits.access == Requires(EnrichmentPermission.PROVIDER_READ)
