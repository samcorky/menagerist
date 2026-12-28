"""RefreshItemLinks: read an item's matches again, keeping what each gives."""

import uuid

import pytest

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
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
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.refresh_item_links import (
    RefreshedLinks,
    RefreshItemLinks,
    RefreshItemLinksCommand,
    SourceNotRead,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
    ProviderImage,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.ports.item_types import ItemType
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
ITEM = uuid.uuid4()


class _Down(InMemoryEnrichmentProvider):
    """A source that cannot answer."""

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        raise ProviderUnavailableError(f"{self.info.label} is down.")


class _Afresh(InMemoryEnrichmentProvider):
    """A source that says whether it was asked afresh."""

    async def fetch_afresh(self, kind: str, external_id: str) -> EnrichedRecord:
        return EnrichedRecord(
            external_id=external_id, kind=kind, fields={"asked": "afresh"}
        )


def _films(
    *, keepable: bool = True, answers: bool = True, afresh: bool = False
) -> InMemoryEnrichmentProvider:
    kind = _Afresh if afresh else InMemoryEnrichmentProvider if answers else _Down
    films = kind(
        ProviderInfo(
            key="films",
            label="Films",
            kinds=(RecordKind(key="movie", label="Films"),),
            storage_allowed=keepable,
        ),
        {"movie": {"m1": ("Back to the Future", {}), "m2": ("Top Secret!", {})}},
    )
    films.images["m1"] = ProviderImage(content_type="image/jpeg", data=b"x")
    return films


async def _world(
    external_id: str = "m1",
    *,
    enabled: bool = True,
    known: bool = True,
    keepable: bool = True,
    answers: bool = True,
    afresh: bool = False,
) -> tuple[RefreshItemLinks, EnrichmentRepos, EnrichmentLink]:
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    link = EnrichmentLink.create(
        ALICE.id, ITEM, "films" if known else "gone", "movie", external_id, {}
    )
    await repos.links.add(link)
    items = InMemoryItemTypes()
    items.add_item(ALICE.id, ITEM, ItemType(type=None))
    use_case = RefreshItemLinks(
        create_in_memory_enrichment_uow(repos),
        InMemoryAccessGuard(),
        ProviderRegistry([_films(keepable=keepable, answers=answers, afresh=afresh)]),
        InMemoryProviderSettings(["films"] if enabled else []),
        items,
    )
    return use_case, repos, link


async def test_a_link_without_a_picture_takes_the_one_its_record_offers() -> None:
    """So a card shows it from now on."""
    use_case, _, link = await _world("m1")

    result = await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert result == RefreshedLinks(pictures=1, read=["films"])
    assert link.image == "m1"


async def test_a_link_that_has_a_picture_is_left_alone_and_the_source_not_asked() -> (
    None
):
    """Nothing to fill in, so nothing is fetched."""
    use_case, _, link = await _world("m1")
    link.see_picture("kept.jpg")

    result = await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert result == RefreshedLinks()
    assert link.image == "kept.jpg"


async def test_a_record_with_no_picture_leaves_the_link_without_one() -> None:
    """Not an error: some records have none."""
    use_case, _, link = await _world("m2")

    result = await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert result == RefreshedLinks(read=["films"])
    assert link.image is None


@pytest.mark.parametrize(("enabled", "known"), [(False, True), (True, False)])
async def test_a_source_that_is_off_or_gone_is_skipped(
    *, enabled: bool, known: bool
) -> None:
    """Quietly: there is nothing to ask."""
    use_case, _, link = await _world("m1", enabled=enabled, known=known)

    result = await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert result == RefreshedLinks()
    assert link.image is None


async def test_a_record_the_source_no_longer_has_is_reported() -> None:
    """Without failing the page or the other sources."""
    use_case, _, link = await _world("missing")

    result = await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    [failed] = result.failed
    assert (failed.provider, result.read) == ("films", [])
    assert "missing" in failed.message
    assert link.image is None


async def test_a_source_that_cannot_answer_is_reported() -> None:
    """The person sees which source to try again later."""
    use_case, _, link = await _world("m1", answers=False)

    result = await use_case.handle(
        RefreshItemLinksCommand(item_id=ITEM, fresh=True), ALICE
    )

    assert result.failed == [SourceNotRead(provider="films", message="Films is down.")]
    assert link.kept is None


async def test_fresh_reads_every_match_asked_for_from_its_source_now() -> None:
    """A picture already kept is no reason to skip it, and the cache is passed by."""
    use_case, _, link = await _world("m1", afresh=True)
    link.see_picture("m1")

    result = await use_case.handle(
        RefreshItemLinksCommand(item_id=ITEM, providers=("films",), fresh=True), ALICE
    )

    assert result == RefreshedLinks(read=["films"])
    assert link.kept is not None
    assert link.kept.fields == {"asked": "afresh"}


async def test_only_the_matches_at_the_sources_asked_for_are_read() -> None:
    """Another source's match is left as it was."""
    use_case, _, link = await _world("m1")

    result = await use_case.handle(
        RefreshItemLinksCommand(item_id=ITEM, providers=("books",), fresh=True), ALICE
    )

    assert result == RefreshedLinks()
    assert link.kept is None


async def test_another_persons_item_is_not_found() -> None:
    """Refused as for any other item the person cannot see."""
    use_case, _, _ = await _world()
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))

    with pytest.raises(ItemNotFoundError):
        await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), bob)
    assert RefreshItemLinks.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_the_record_read_for_a_picture_is_kept_on_the_link() -> None:
    """With or without a picture, what the source gave is kept to show later."""
    use_case, _, link = await _world("m2")

    await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert link.kept is not None
    assert link.kept.external_id == "m2"
    assert link.kept.read_at is not None


async def test_a_source_whose_terms_forbid_keeping_keeps_nothing() -> None:
    """The picture is still taken; the record is not kept."""
    use_case, _, link = await _world("m1", keepable=False)

    await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert link.image == "m1"
    assert link.kept is None


async def test_nothing_new_from_a_source_that_keeps_nothing_leaves_the_link() -> None:
    """No picture and no record to keep: the link is not saved again."""
    use_case, _, link = await _world("m2", keepable=False)
    before = link.updated_at

    await use_case.handle(RefreshItemLinksCommand(item_id=ITEM), ALICE)

    assert (link.image, link.kept, link.updated_at) == (None, None, before)
