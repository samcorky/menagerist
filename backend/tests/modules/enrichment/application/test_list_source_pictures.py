"""ListSourcePictures: the live picture a page of items shows when it has no cover."""

import uuid

from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.list_source_pictures import (
    ListSourcePictures,
    ListSourcePicturesQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _provider(key: str) -> InMemoryEnrichmentProvider:
    return InMemoryEnrichmentProvider(
        ProviderInfo(
            key=key,
            label=key.title(),
            kinds=(RecordKind(key="thing", label="Things"),),
        ),
        {"thing": {}},
    )


async def _use_case(
    links: list[EnrichmentLink], *, enabled: list[str]
) -> ListSourcePictures:
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
    )
    for link in links:
        await repos.links.add(link)
    return ListSourcePictures(
        repos,
        InMemoryAccessGuard(),
        ProviderRegistry([_provider("films"), _provider("books")]),
        InMemoryProviderSettings(enabled),
    )


def _link(item: uuid.UUID, provider: str, image: str | None) -> EnrichmentLink:
    link = EnrichmentLink.create(ALICE.id, item, provider, "thing", "x", {})
    link.see_picture(image)
    return link


async def test_each_item_gets_the_picture_of_its_first_source_that_has_one() -> None:
    """In the order of the sources' keys, so the answer does not change by chance."""
    use_case = await _use_case(
        [
            _link(A, "films", "f.jpg"),
            _link(A, "books", "b.jpg"),
            _link(B, "films", None),
            _link(C, "films", "c.jpg"),
        ],
        enabled=["films", "books"],
    )

    found = await use_case.handle(ListSourcePicturesQuery(item_ids=[A, B, C]), ALICE)

    assert {i: (p.provider, p.ref) for i, p in found.items()} == {
        A: ("books", "b.jpg"),
        C: ("films", "c.jpg"),
    }


async def test_a_picture_from_a_source_that_is_off_is_not_offered() -> None:
    """The same rule as the item page: an off source is not asked or shown."""
    use_case = await _use_case(
        [_link(A, "films", "f.jpg"), _link(B, "books", "b.jpg")], enabled=["books"]
    )

    found = await use_case.handle(ListSourcePicturesQuery(item_ids=[A, B]), ALICE)

    assert list(found) == [B]


async def test_a_picture_from_a_source_the_server_no_longer_has_is_skipped() -> None:
    """A link whose source is gone is left alone, not an error."""
    use_case = await _use_case([_link(A, "gone", "g.jpg")], enabled=["films"])

    assert await use_case.handle(ListSourcePicturesQuery(item_ids=[A]), ALICE) == {}


async def test_one_persons_links_are_not_shown_to_another() -> None:
    """Reads are scoped to the person asking."""
    use_case = await _use_case([_link(A, "films", "f.jpg")], enabled=["films"])

    assert await use_case.handle(ListSourcePicturesQuery(item_ids=[A]), BOB) == {}


async def test_asking_about_no_items_asks_nothing() -> None:
    """An empty page needs no read."""
    use_case = await _use_case([], enabled=["films"])

    assert await use_case.handle(ListSourcePicturesQuery(item_ids=[]), ALICE) == {}
    assert ListSourcePictures.access == Content(EnrichmentPermission.SOURCE_READ)
