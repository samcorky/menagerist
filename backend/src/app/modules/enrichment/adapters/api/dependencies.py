from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.enrichment_area_outlines import (
    LookedUpAreaOutlines,
    get_enrichment_area_outlines,
)
from app.entrypoints.api.shared.bridges.enrichment_item_fields import (
    GraphItemFields,
    get_enrichment_item_fields,
)
from app.entrypoints.api.shared.bridges.enrichment_item_pictures import (
    MediaItemPictures,
    get_enrichment_item_pictures,
)
from app.entrypoints.api.shared.bridges.enrichment_item_types import (
    GraphItemTypes,
    get_enrichment_item_types,
)
from app.entrypoints.api.shared.bridges.enrichment_kept_pictures import (
    MediaKeptPictures,
    get_enrichment_kept_pictures,
)
from app.entrypoints.api.shared.bridges.link_history import build_link_history

# Re-exported: they moved to `shared_dependencies`; callers and tests name them here.
from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_enrichment_repos as get_enrichment_repos,
    get_provider_registry as get_provider_registry,
    get_provider_settings as get_provider_settings,
    get_source_health_log as get_source_health_log,
)
from app.modules.enrichment.adapters.persistence.short_lived_source_cache import (
    ShortLivedSourceCache,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_enrichment_uow,
)
from app.modules.enrichment.application.apply_all_sources import ApplyAllSources
from app.modules.enrichment.application.apply_review import ApplyReview
from app.modules.enrichment.application.apply_run_fills import ApplyRunFills
from app.modules.enrichment.application.clear_source_cache import ClearSourceCache
from app.modules.enrichment.application.enrich_now import EnrichNow
from app.modules.enrichment.application.find_elsewhere import FindElsewhere
from app.modules.enrichment.application.find_possible_matches import FindPossibleMatches
from app.modules.enrichment.application.get_candidate_image import GetCandidateImage
from app.modules.enrichment.application.get_type_sources import GetTypeSources
from app.modules.enrichment.application.link_item import LinkItem
from app.modules.enrichment.application.list_enrichment_providers import (
    ListEnrichmentProviders,
)
from app.modules.enrichment.application.list_item_sources import ListItemSources
from app.modules.enrichment.application.list_rejected_matches import ListRejectedMatches
from app.modules.enrichment.application.list_source_credits import ListSourceCredits
from app.modules.enrichment.application.list_source_records import ListSourceRecords
from app.modules.enrichment.application.look_up_records import LookUpRecords
from app.modules.enrichment.application.look_up_source_record import LookUpSourceRecord
from app.modules.enrichment.application.refresh_source_pictures import (
    RefreshSourcePictures,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.reject_match import RejectMatch
from app.modules.enrichment.application.restore_match import RestoreMatch
from app.modules.enrichment.application.review_all_sources import ReviewAllSources
from app.modules.enrichment.application.review_item import ReviewItem
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.application.search_candidates import SearchCandidates
from app.modules.enrichment.application.set_type_sources import SetTypeSources
from app.modules.enrichment.application.suggest_item_matches import SuggestItemMatches
from app.modules.enrichment.application.take_back_field import TakeBackField
from app.modules.enrichment.application.undo_review import UndoReview
from app.modules.enrichment.application.unlink_item import UnlinkItem
from app.modules.enrichment.ports.provider_settings import ProviderSettings
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.platform.database import get_session_factory
from app.platform.short_lived_store import get_short_lived_store
from app.shared_kernel.access_guard import AccessGuard
from app.shared_kernel.short_lived_store import ShortLivedStore


def get_list_enrichment_providers_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> ListEnrichmentProviders:
    return ListEnrichmentProviders(guard, registry, settings)


def get_get_candidate_image_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> GetCandidateImage:
    return GetCandidateImage(guard, registry, settings)


def get_clear_source_cache_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    store: Annotated[ShortLivedStore, Depends(get_short_lived_store)],
) -> ClearSourceCache:
    return ClearSourceCache(guard, registry, ShortLivedSourceCache(store))


def get_list_source_credits_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    kept: Annotated[MediaKeptPictures, Depends(get_enrichment_kept_pictures)],
) -> ListSourceCredits:
    return ListSourceCredits(guard, registry, settings, kept)


def get_save_source_picture_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    pictures: Annotated[MediaItemPictures, Depends(get_enrichment_item_pictures)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> SaveSourcePicture:
    return SaveSourcePicture(guard, registry, settings, pictures, item_types)


def get_enrichment_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> EnrichmentUnitOfWork:
    """Return a unit of work over the enrichment tables, for commands."""
    return create_enrichment_uow(session_factory, build_link_history)


def get_set_type_sources_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> SetTypeSources:
    return SetTypeSources(uow, guard, registry, settings, item_types)


def get_get_type_sources_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> GetTypeSources:
    return GetTypeSources(repos, guard, registry, settings, item_types)


def get_list_item_sources_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
) -> ListItemSources:
    return ListItemSources(repos, guard, registry, settings, item_types, item_fields)


def get_search_candidates_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> SearchCandidates:
    return SearchCandidates(repos, guard, registry, settings, item_types)


def get_look_up_records_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> LookUpRecords:
    return LookUpRecords(repos, guard, registry, settings)


def get_list_source_records_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> ListSourceRecords:
    return ListSourceRecords(repos, guard, registry, settings)


def get_look_up_source_record_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> LookUpSourceRecord:
    return LookUpSourceRecord(repos, guard, registry, settings)


def get_find_elsewhere_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> FindElsewhere:
    return FindElsewhere(repos, guard, registry, settings)


def get_suggest_item_matches_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
) -> SuggestItemMatches:
    return SuggestItemMatches(repos, guard, registry, settings, item_types, item_fields)


def get_find_possible_matches_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> FindPossibleMatches:
    return FindPossibleMatches(repos, guard, registry, settings, item_types)


def get_link_item_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> LinkItem:
    return LinkItem(uow, guard, registry, settings, item_types)


def get_refresh_source_pictures_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> RefreshSourcePictures:
    return RefreshSourcePictures(uow, guard, registry, settings, item_types)


def get_reject_match_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> RejectMatch:
    return RejectMatch(uow, guard, item_types)


def get_restore_match_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> RestoreMatch:
    return RestoreMatch(uow, guard, item_types)


def get_list_rejected_matches_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> ListRejectedMatches:
    return ListRejectedMatches(repos, guard, item_types)


def get_unlink_item_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
) -> UnlinkItem:
    return UnlinkItem(uow, guard, item_types)


def get_review_item_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
) -> ReviewItem:
    return ReviewItem(repos, guard, registry, settings, item_types, item_fields)


def get_review_all_sources_use_case(
    repos: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    pictures: Annotated[MediaItemPictures, Depends(get_enrichment_item_pictures)],
) -> ReviewAllSources:
    return ReviewAllSources(
        repos, guard, registry, settings, item_types, item_fields, pictures
    )


def get_apply_run_fills_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    review: Annotated[ReviewAllSources, Depends(get_review_all_sources_use_case)],
    apply: Annotated[ApplyAllSources, Depends(get_apply_all_sources_use_case)],
) -> ApplyRunFills:
    return ApplyRunFills(uow, guard, review, apply)


def get_apply_all_sources_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    store: Annotated[ShortLivedStore, Depends(get_undo_store)],
    pictures: Annotated[MediaItemPictures, Depends(get_enrichment_item_pictures)],
    save_picture: Annotated[
        SaveSourcePicture, Depends(get_save_source_picture_use_case)
    ],
    outlines: Annotated[LookedUpAreaOutlines, Depends(get_enrichment_area_outlines)],
) -> ApplyAllSources:
    return ApplyAllSources(
        uow,
        guard,
        registry,
        settings,
        item_types,
        item_fields,
        store,
        pictures,
        save_picture,
        outlines,
    )


def get_enrich_now_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    store: Annotated[ShortLivedStore, Depends(get_undo_store)],
    pictures: Annotated[MediaItemPictures, Depends(get_enrichment_item_pictures)],
    save_picture: Annotated[
        SaveSourcePicture, Depends(get_save_source_picture_use_case)
    ],
) -> EnrichNow:
    return EnrichNow(
        uow,
        guard,
        registry,
        settings,
        item_types,
        item_fields,
        store,
        pictures,
        save_picture,
    )


def get_apply_review_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
    item_types: Annotated[GraphItemTypes, Depends(get_enrichment_item_types)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    store: Annotated[ShortLivedStore, Depends(get_undo_store)],
    outlines: Annotated[LookedUpAreaOutlines, Depends(get_enrichment_area_outlines)],
) -> ApplyReview:
    return ApplyReview(
        uow, guard, registry, settings, item_types, item_fields, store, outlines
    )


def get_undo_store() -> ShortLivedStore:
    """Where what is needed to undo an apply is kept, for a short while."""
    return get_short_lived_store()


def get_take_back_field_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    store: Annotated[ShortLivedStore, Depends(get_undo_store)],
) -> TakeBackField:
    return TakeBackField(uow, guard, item_fields, store)


def get_undo_review_use_case(
    uow: Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    item_fields: Annotated[GraphItemFields, Depends(get_enrichment_item_fields)],
    store: Annotated[ShortLivedStore, Depends(get_undo_store)],
    pictures: Annotated[MediaItemPictures, Depends(get_enrichment_item_pictures)],
) -> UndoReview:
    return UndoReview(uow, guard, item_fields, store, pictures)
