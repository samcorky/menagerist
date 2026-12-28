"""RefreshSourcePictures: give a link made before pictures were kept its picture."""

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
from app.modules.enrichment.application.refresh_source_pictures import (
    RefreshSourcePictures,
    RefreshSourcePicturesCommand,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.provider import (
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


def _films(*, keepable: bool = True) -> InMemoryEnrichmentProvider:
    films = InMemoryEnrichmentProvider(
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
) -> tuple[RefreshSourcePictures, EnrichmentRepos, EnrichmentLink]:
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
    use_case = RefreshSourcePictures(
        create_in_memory_enrichment_uow(repos),
        InMemoryAccessGuard(),
        ProviderRegistry([_films(keepable=keepable)]),
        InMemoryProviderSettings(["films"] if enabled else []),
        items,
    )
    return use_case, repos, link


async def test_a_link_without_a_picture_takes_the_one_its_record_offers() -> None:
    """So a card shows it from now on."""
    use_case, _, link = await _world("m1")

    changed = await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert changed == 1
    assert link.image == "m1"


async def test_a_link_that_has_a_picture_is_left_alone_and_the_source_not_asked() -> (
    None
):
    """Nothing to fill in, so nothing is fetched."""
    use_case, _, link = await _world("m1")
    link.see_picture("kept.jpg")

    changed = await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert changed == 0
    assert link.image == "kept.jpg"


async def test_a_record_with_no_picture_leaves_the_link_without_one() -> None:
    """Not an error: some records have none."""
    use_case, _, link = await _world("m2")

    changed = await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert changed == 0
    assert link.image is None


@pytest.mark.parametrize(
    ("enabled", "known", "external_id"),
    [(False, True, "m1"), (True, False, "m1"), (True, True, "missing")],
)
async def test_a_source_that_is_off_gone_or_without_the_record_is_skipped(
    *, enabled: bool, known: bool, external_id: str
) -> None:
    """Quietly: this runs as a page opens, so it never fails the page."""
    use_case, _, link = await _world(external_id, enabled=enabled, known=known)

    changed = await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert changed == 0
    assert link.image is None


async def test_another_persons_item_is_not_found() -> None:
    """Refused as for any other item the person cannot see."""
    use_case, _, _ = await _world()
    bob = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))

    with pytest.raises(ItemNotFoundError):
        await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), bob)
    assert RefreshSourcePictures.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_the_record_read_for_a_picture_is_kept_on_the_link() -> None:
    """With or without a picture, what the source gave is kept to show later."""
    use_case, _, link = await _world("m2")

    await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert link.kept is not None
    assert link.kept.external_id == "m2"
    assert link.kept.read_at is not None


async def test_a_source_whose_terms_forbid_keeping_keeps_nothing() -> None:
    """The picture is still taken; the record is not kept."""
    use_case, _, link = await _world("m1", keepable=False)

    await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert link.image == "m1"
    assert link.kept is None


async def test_nothing_new_from_a_source_that_keeps_nothing_leaves_the_link() -> None:
    """No picture and no record to keep: the link is not saved again."""
    use_case, _, link = await _world("m2", keepable=False)
    before = link.updated_at

    await use_case.handle(RefreshSourcePicturesCommand(item_id=ITEM), ALICE)

    assert (link.image, link.kept, link.updated_at) == (None, None, before)
