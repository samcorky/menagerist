import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.parameters import NodeId, NodeTypeId
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.http.rate_limit import (
    RATE_LIMITED_RESPONSE,
    RateLimitBucket,
    rate_limited,
)
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.enrichment.adapters.api.dependencies import (
    get_apply_all_sources_use_case,
    get_apply_review_use_case,
    get_clear_source_cache_use_case,
    get_enrich_now_use_case,
    get_find_elsewhere_use_case,
    get_find_possible_matches_use_case,
    get_get_candidate_image_use_case,
    get_get_type_sources_use_case,
    get_link_item_use_case,
    get_list_enrichment_providers_use_case,
    get_list_item_sources_use_case,
    get_list_rejected_matches_use_case,
    get_list_source_credits_use_case,
    get_list_source_records_use_case,
    get_look_up_records_use_case,
    get_look_up_source_record_use_case,
    get_refresh_source_pictures_use_case,
    get_reject_match_use_case,
    get_restore_match_use_case,
    get_review_all_sources_use_case,
    get_review_item_use_case,
    get_save_source_picture_use_case,
    get_search_candidates_use_case,
    get_set_type_sources_use_case,
    get_suggest_item_matches_use_case,
    get_take_back_field_use_case,
    get_undo_review_use_case,
    get_unlink_item_use_case,
)
from app.modules.enrichment.adapters.api.enrichment.schemas import (
    APPLY_COMPARISON_EXAMPLE,
    APPLY_EXAMPLE,
    CANDIDATE_EXAMPLE,
    COMBINED_REVIEW_EXAMPLE,
    ENRICH_NOW_EXAMPLE,
    ITEM_SOURCE_EXAMPLE,
    ITEM_SOURCE_LINK_EXAMPLE,
    LOOKUP_GROUP_EXAMPLE,
    PROVIDER_EXAMPLE,
    REJECTED_MATCH_EXAMPLE,
    REVIEW_EXAMPLE,
    TAKE_BACK_EXAMPLE,
    TYPE_SOURCE_EXAMPLE,
    UNDO_EXAMPLE,
    ApplyComparisonRequest,
    ApplyComparisonResponse,
    ApplyReviewRequest,
    ApplyReviewResponse,
    CandidatePageResponse,
    ClearedCacheResponse,
    CombinedReviewRequest,
    CombinedReviewResponse,
    EnrichmentProviderResponse,
    EnrichNowResponse,
    ItemSourceLinkResponse,
    ItemSourceResponse,
    LinkItemRequest,
    LookupGroupResponse,
    LookUpRequest,
    PossibleMatchesRequest,
    RejectedMatchResponse,
    RejectMatchRequest,
    ReviewRequest,
    ReviewResponse,
    SavedSourcePictureResponse,
    SaveSourcePictureRequest,
    SearchSourceRequest,
    SetTypeSourcesRequest,
    SourceCreditResponse,
    SourceRecordResponse,
    SourceRecordsPageResponse,
    SourceSearchRequest,
    TakeBackResponse,
    TypeSourceResponse,
    UndoReviewRequest,
    UndoReviewResponse,
    link_response,
)
from app.modules.enrichment.application.apply_all_sources import ApplyAllSources
from app.modules.enrichment.application.apply_review import ApplyReview
from app.modules.enrichment.application.clear_source_cache import (
    ClearSourceCache,
    ClearSourceCacheCommand,
)
from app.modules.enrichment.application.enrich_now import EnrichNow, EnrichNowCommand
from app.modules.enrichment.application.find_elsewhere import (
    FindElsewhere,
    FindElsewhereQuery,
)
from app.modules.enrichment.application.find_possible_matches import FindPossibleMatches
from app.modules.enrichment.application.get_candidate_image import (
    GetCandidateImage,
    GetCandidateImageQuery,
)
from app.modules.enrichment.application.get_type_sources import (
    GetTypeSources,
    GetTypeSourcesQuery,
)
from app.modules.enrichment.application.link_item import LinkItem
from app.modules.enrichment.application.list_enrichment_providers import (
    ListEnrichmentProviders,
    ListEnrichmentProvidersQuery,
)
from app.modules.enrichment.application.list_item_sources import (
    ListItemSources,
    ListItemSourcesQuery,
)
from app.modules.enrichment.application.list_rejected_matches import (
    ListRejectedMatches,
    ListRejectedMatchesQuery,
)
from app.modules.enrichment.application.list_source_credits import (
    ListSourceCredits,
    ListSourceCreditsQuery,
)
from app.modules.enrichment.application.list_source_records import ListSourceRecords
from app.modules.enrichment.application.look_up_records import LookUpRecords
from app.modules.enrichment.application.look_up_source_record import (
    LookUpSourceRecord,
    LookUpSourceRecordQuery,
)
from app.modules.enrichment.application.refresh_source_pictures import (
    RefreshSourcePictures,
    RefreshSourcePicturesCommand,
)
from app.modules.enrichment.application.reject_match import RejectMatch
from app.modules.enrichment.application.restore_match import (
    RestoreMatch,
    RestoreMatchCommand,
)
from app.modules.enrichment.application.review_all_sources import ReviewAllSources
from app.modules.enrichment.application.review_item import ReviewItem
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.application.search_candidates import SearchCandidates
from app.modules.enrichment.application.set_type_sources import SetTypeSources
from app.modules.enrichment.application.suggest_item_matches import (
    SuggestItemMatches,
    SuggestItemMatchesQuery,
)
from app.modules.enrichment.application.take_back_field import (
    TakeBackField,
    TakeBackFieldCommand,
)
from app.modules.enrichment.application.undo_review import UndoReview
from app.modules.enrichment.application.unlink_item import UnlinkItem, UnlinkItemCommand
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    LinkNotFoundError,
    NothingToTakeBackError,
    PicturesNotSavableError,
    ProviderDisabledError,
    ProviderUnavailableError,
    SourceNotUsedError,
    StorageNotAllowedError,
    TypeNotFoundError,
    UndoUnavailableError,
    UnknownProviderError,
    UnknownRecordKindError,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    StaleVersionError,
    ValidationError,
)

router = APIRouter(
    prefix="/enrichment", tags=["Enrichment"], route_class=PermissionAwareRoute
)

_TYPE_ID_EXAMPLE = "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"
ProviderKey = Annotated[str, Path(description="The key of the outside source.")]
ImageRef = Annotated[
    str,
    Path(
        max_length=512,
        description="The source's reference to a picture, from a search result.",
    ),
]
_BINARY = {"type": "string", "format": "binary", "description": "The picture's bytes."}


@router.get(
    "/sources",
    response_model=list[EnrichmentProviderResponse],
    operation_id="list_enrichment_providers",
    responses={200: {"content": {"application/json": {"example": [PROVIDER_EXAMPLE]}}}},
)
async def list_enrichment_providers(
    use_case: Annotated[
        ListEnrichmentProviders, Depends(get_list_enrichment_providers_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[EnrichmentProviderResponse]:
    """List the outside sources an administrator has turned on.

    Every source is off until an administrator turns it on, so this is empty on a new
    install. A source's key is never returned; `needs_api_key` only says one was needed.
    """
    infos = await use_case.handle(ListEnrichmentProvidersQuery(), actor)
    return [EnrichmentProviderResponse.from_domain(info) for info in infos]


@router.delete(
    "/cache",
    response_model=ClearedCacheResponse,
    operation_id="clear_all_source_caches",
)
async def clear_all_source_caches(
    use_case: Annotated[ClearSourceCache, Depends(get_clear_source_cache_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ClearedCacheResponse:
    """Forget every cached lookup of every source; an administrator's action.

    Not needed for correctness, since entries expire. Only a count is returned: what
    was cached is never listed.
    """
    cleared = await use_case.handle(ClearSourceCacheCommand(), actor)
    return ClearedCacheResponse(entries=cleared.entries, sources=cleared.sources)


@router.delete(
    "/sources/{provider}/cache",
    response_model=ClearedCacheResponse,
    operation_id="clear_source_cache",
    responses={
        **error_response(
            UnknownProviderError, detail="There is no enrichment source called 'nope'."
        ),
    },
)
async def clear_source_cache(
    provider: ProviderKey,
    use_case: Annotated[ClearSourceCache, Depends(get_clear_source_cache_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ClearedCacheResponse:
    """Forget every cached lookup of one source; an administrator's action.

    A source that is turned off can still be cleared.
    """
    cleared = await use_case.handle(ClearSourceCacheCommand(provider=provider), actor)
    return ClearedCacheResponse(entries=cleared.entries, sources=cleared.sources)


@router.get(
    "/credits",
    response_model=list[SourceCreditResponse],
    operation_id="list_source_credits",
)
async def list_source_credits(
    use_case: Annotated[ListSourceCredits, Depends(get_list_source_credits_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[SourceCreditResponse]:
    """List the sources owed a credit, in the order of their keys.

    Those turned on, and those turned off while a picture kept from them still exists,
    so a source is credited for what it supplied for as long as that is on the server.
    """
    credits = await use_case.handle(ListSourceCreditsQuery(), actor)
    return [SourceCreditResponse.from_domain(credit) for credit in credits]


@router.get(
    "/sources/{provider}/images/{ref}",
    operation_id="get_candidate_image",
    response_class=Response,
    response_model=None,
    dependencies=[Depends(rate_limited(RateLimitBucket.THUMBNAILS))],
    responses={
        **RATE_LIMITED_RESPONSE,
        200: {
            "content": {
                "image/jpeg": {"schema": _BINARY},
                "image/png": {"schema": _BINARY},
                "image/gif": {"schema": _BINARY},
            }
        },
        **error_response(NotFoundError, detail="Open Library has no such cover."),
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'open_library' is not turned on.",
        ),
        **error_response(
            ProviderUnavailableError,
            detail="The source could not be reached. Try again in a moment.",
        ),
    },
)
async def get_candidate_image(
    provider: ProviderKey,
    ref: ImageRef,
    use_case: Annotated[GetCandidateImage, Depends(get_get_candidate_image_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    size: Annotated[
        Literal["small", "large"],
        Query(
            description="`large` is the source's bigger version, to look at on an "
            + "item's page. It is shown live and not kept, like the small one."
        ),
    ] = "small",
) -> Response:
    """Return the picture a search result offered, such as a book's cover.

    It is fetched from the source when asked for and is never stored here, so it
    shares the allowance of the other small images. The browser may keep it for a
    day, or less where the source's terms say so.
    """
    image = await use_case.handle(
        GetCandidateImageQuery(provider=provider, ref=ref, large=size == "large"),
        actor,
    )
    return Response(
        content=image.data,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, max-age="
            + str(int(image.max_age.total_seconds())),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/types/{node_type_id}/sources",
    response_model=list[TypeSourceResponse],
    operation_id="list_type_sources",
    responses={
        200: {"content": {"application/json": {"example": [TYPE_SOURCE_EXAMPLE]}}},
        **error_response(
            TypeNotFoundError, detail=f"Item type {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def list_type_sources(
    node_type_id: NodeTypeId,
    use_case: Annotated[GetTypeSources, Depends(get_get_type_sources_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[TypeSourceResponse]:
    """List the sources an item type is enriched from.

    Only what the type set itself: a subtype that has set none is not given its
    parent's here. A source an administrator has since turned off is still listed,
    with `enabled` false.
    """
    views = await use_case.handle(GetTypeSourcesQuery(type_id=node_type_id), actor)
    return [TypeSourceResponse.from_domain(view) for view in views]


@router.put(
    "/types/{node_type_id}/sources",
    response_model=list[TypeSourceResponse],
    operation_id="set_type_sources",
    responses={
        200: {"content": {"application/json": {"example": [TYPE_SOURCE_EXAMPLE]}}},
        **error_response(
            TypeNotFoundError, detail=f"Item type {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            UnknownProviderError, detail="There is no enrichment source called 'nope'."
        ),
        **error_response(
            UnknownRecordKindError,
            detail="'The Movie Database' does not search 'book'.",
        ),
    },
)
async def set_type_sources(
    node_type_id: NodeTypeId,
    payload: SetTypeSourcesRequest,
    use_case: Annotated[SetTypeSources, Depends(get_set_type_sources_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[TypeSourceResponse]:
    """Replace the sources an item type is enriched from.

    The list is the whole set, and its order is the order the type uses its sources
    in (the first is used first and wins where two give the same field): a source left
    out is removed and an empty list clears it. A source that is turned off is
    accepted and kept. A mapping may only name fields the type has, those of its
    parent included.
    """
    views = await use_case.handle(payload.to_command(node_type_id), actor)
    return [TypeSourceResponse.from_domain(view) for view in views]


@router.get(
    "/items/{item_id}/sources",
    response_model=list[ItemSourceResponse],
    operation_id="list_item_sources",
    responses={
        200: {"content": {"application/json": {"example": [ITEM_SOURCE_EXAMPLE]}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def list_item_sources(
    item_id: NodeId,
    use_case: Annotated[ListItemSources, Depends(get_list_item_sources_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[ItemSourceResponse]:
    """List the sources the Enrich button offers for an item.

    Empty when the type of the item has no source turned on, and then there is no
    button. A subtype that has set none uses its parent's. Each source carries the
    record the item is already matched to, if any.
    """
    sources = await use_case.handle(ListItemSourcesQuery(item_id=item_id), actor)
    return [ItemSourceResponse.from_domain(source) for source in sources]


@router.post(
    "/items/{item_id}/search",
    response_model=CandidatePageResponse,
    operation_id="search_item_candidates",
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "records": [{"record": CANDIDATE_EXAMPLE, "other_items": 0}],
                        "has_more": False,
                    }
                }
            }
        },
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item is not set up to be enriched from 'tmdb'.",
        ),
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'tmdb' is not turned on.",
        ),
        **error_response(
            ProviderUnavailableError,
            detail="The source could not be reached. Try again in a moment.",
        ),
    },
)
async def search_item_candidates(
    item_id: NodeId,
    payload: SearchSourceRequest,
    use_case: Annotated[SearchCandidates, Depends(get_search_candidates_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CandidatePageResponse:
    """Search a source for records that could be this item.

    It looks for the kind of record the item's type is set to use, best match first.
    It is a `POST` because it asks an outside service, which a `GET` must not do, and
    it changes nothing on the item.
    """
    page = await use_case.handle(payload.to_query(item_id), actor)
    return CandidatePageResponse.from_domain(page, payload.provider)


@router.post(
    "/lookup",
    response_model=list[LookupGroupResponse],
    operation_id="look_up_records",
    responses={
        200: {"content": {"application/json": {"example": [LOOKUP_GROUP_EXAMPLE]}}},
        **error_response(ValidationError, detail="Enter something to look up."),
    },
)
async def look_up_records(
    payload: LookUpRequest,
    use_case: Annotated[LookUpRecords, Depends(get_look_up_records_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[LookupGroupResponse]:
    """Look for records across the sources the person's item types use.

    One group for each turned-on source and kind some type of the person is set up for,
    each with its best few matches and the items already matched to them. Nothing is
    created or linked. A source that cannot be reached gives a group with a `failure`
    and no records, and the others are still answered. The credit each source asks
    for is on the list of sources, not repeated here. It is a `POST` because it asks
    outside services, which a `GET` must not do.
    """
    groups = await use_case.handle(payload.to_query(), actor)
    return [LookupGroupResponse.from_domain(group) for group in groups]


@router.post(
    "/sources/{provider}/kinds/{kind}/search",
    response_model=SourceRecordsPageResponse,
    operation_id="search_source_records",
    responses={
        **error_response(ValidationError, detail="Enter something to look up."),
        **error_response(
            NotFoundError, detail="No turned-on source offers 'movie' at 'tmdb'."
        ),
    },
)
async def search_source_records(
    provider: Annotated[str, Path(description="Key of the source.")],
    kind: Annotated[str, Path(description="Key of the kind of record.")],
    payload: SourceSearchRequest,
    use_case: Annotated[ListSourceRecords, Depends(get_list_source_records_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> SourceRecordsPageResponse:
    """Page through one source's records of one kind, in the source's own order.

    The lookup gives the best few of each kind; this is the rest of one of them, a
    page at a time, by `cursor`. Each record lists the items already matched to it.
    The order is the source's ranking, so there is no `sort`, and no total, as the
    sources count their matches loosely. At most 200 records in. It is a `POST`
    because it asks an outside service, which a `GET` must not do.
    """
    page = await use_case.handle(payload.to_query(provider, kind), actor)
    return SourceRecordsPageResponse.from_page(page, provider)


@router.post(
    "/sources/{provider}/kinds/{kind}/records/{external_id}/lookup",
    response_model=SourceRecordResponse,
    operation_id="look_up_source_record",
    responses={
        **error_response(
            NotFoundError, detail="No turned-on source offers 'movie' at 'tmdb'."
        ),
    },
)
async def look_up_source_record(
    provider: Annotated[str, Path(description="Key of the source.")],
    kind: Annotated[str, Path(description="Key of the kind of record.")],
    external_id: Annotated[
        str, Path(max_length=64, description="The source's own id for the record.")
    ],
    use_case: Annotated[
        LookUpSourceRecord, Depends(get_look_up_source_record_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> SourceRecordResponse:
    """One record at a source, what the source links to it, and which are the person's.

    The groups are what the source states as facts (a film's cast and the collection
    it is part of, a person's films, an author's books), never its recommendations.
    Each record lists the person's items matched to it, and each group the item types
    whose saved sources take its kind. The pictures are the record's own, then the
    same thing's at other turned-on sources the person's items are matched at. Nothing
    is created or linked. It is a `POST` because it asks outside services, which a
    `GET` must not do.
    """
    view = await use_case.handle(
        LookUpSourceRecordQuery(provider=provider, kind=kind, external_id=external_id),
        actor,
    )
    return SourceRecordResponse.from_view(view)


@router.post(
    "/sources/{provider}/kinds/{kind}/records/{external_id}/elsewhere",
    response_model=list[LookupGroupResponse],
    operation_id="find_source_record_elsewhere",
    responses={
        200: {"content": {"application/json": {"example": [LOOKUP_GROUP_EXAMPLE]}}},
        **error_response(
            NotFoundError, detail="No turned-on source offers 'movie' at 'tmdb'."
        ),
    },
)
async def find_source_record_elsewhere(
    provider: Annotated[str, Path(description="Key of the source.")],
    kind: Annotated[str, Path(description="Key of the kind of record.")],
    external_id: Annotated[
        str, Path(max_length=64, description="The source's own id for the record.")
    ],
    use_case: Annotated[FindElsewhere, Depends(get_find_elsewhere_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[LookupGroupResponse]:
    """The same record at each other turned-on source, met through shared ids.

    One group for each other source that knows one of the record's shared ids (IMDb,
    Wikidata, ISBN, or a source's own number as another states it), with the items
    already matched to it. A source that cannot be reached gives a group with a
    `failure`. Nothing is guessed from names, created or linked. It is a `POST`
    because it asks outside services, which a `GET` must not do.
    """
    query = FindElsewhereQuery(provider=provider, kind=kind, external_id=external_id)
    groups = await use_case.handle(query, actor)
    return [LookupGroupResponse.from_domain(group) for group in groups]


@router.post(
    "/items/{item_id}/suggestions",
    response_model=list[LookupGroupResponse],
    operation_id="suggest_item_matches",
    responses={
        200: {"content": {"application/json": {"example": [LOOKUP_GROUP_EXAMPLE]}}},
        **error_response(ItemNotFoundError, detail="Item not found."),
    },
)
async def suggest_item_matches(
    item_id: NodeId,
    use_case: Annotated[SuggestItemMatches, Depends(get_suggest_item_matches_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[LookupGroupResponse]:
    """The records an item could also be matched to, found by shared ids.

    For each of the item type's turned-on sources the item is not matched at, the one
    record that shares an id with those it is matched to; a source answering with
    several suggests none, and one that cannot be reached gives a `failure`. Nothing
    is matched: use the item's link route for that. It is a `POST` because it asks
    outside services, which a `GET` must not do.
    """
    groups = await use_case.handle(SuggestItemMatchesQuery(item_id=item_id), actor)
    return [LookupGroupResponse.from_domain(group) for group in groups]


@router.post(
    "/items/{item_id}/possibilities",
    response_model=list[LookupGroupResponse],
    operation_id="find_possible_matches",
    responses={
        200: {"content": {"application/json": {"example": [LOOKUP_GROUP_EXAMPLE]}}},
        **error_response(ItemNotFoundError, detail="Item not found."),
    },
)
async def find_possible_matches(
    item_id: NodeId,
    payload: PossibleMatchesRequest,
    use_case: Annotated[
        FindPossibleMatches, Depends(get_find_possible_matches_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[LookupGroupResponse]:
    """The records that may be the item, found by its name, for a person to judge.

    For each of the item type's turned-on sources the item is not matched at, up to
    three records of that name, leaving out any ruled out for the item. A name alone
    cannot settle a match, so nothing is matched: use the item's link route to accept
    one, or the rejections route to rule one out. A source that cannot be reached
    gives a `failure`. It is a `POST` because it asks outside services.
    """
    groups = await use_case.handle(payload.to_query(item_id), actor)
    return [LookupGroupResponse.from_domain(group) for group in groups]


@router.post(
    "/items/{item_id}/pictures",
    response_model=SavedSourcePictureResponse,
    status_code=201,
    operation_id="save_source_picture",
    responses={
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'tmdb' is not turned on.",
        ),
        **error_response(
            PicturesNotSavableError,
            detail="TMDB's terms do not allow saving its pictures.",
        ),
        **error_response(NotFoundError, detail="TMDB has no such picture."),
        **error_response(
            ProviderUnavailableError,
            detail="The source could not be reached. Try again in a moment.",
        ),
    },
)
async def save_source_picture(
    item_id: NodeId,
    payload: SaveSourcePictureRequest,
    use_case: Annotated[SaveSourcePicture, Depends(get_save_source_picture_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> SavedSourcePictureResponse:
    """Keep a source's picture as the item's own file, at the size worth keeping.

    Only for a source whose terms allow its pictures to be kept. The file is checked as
    any upload is, and can be put in one of the item's sets and made its cover.
    """
    asset_id = await use_case.handle(payload.to_command(item_id), actor)
    return SavedSourcePictureResponse(asset_id=asset_id)


@router.put(
    "/items/{item_id}/links/{provider}",
    response_model=ItemSourceLinkResponse,
    operation_id="link_item_to_record",
    responses={
        200: {"content": {"application/json": {"example": ITEM_SOURCE_LINK_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item is not set up to be enriched from 'tmdb'.",
        ),
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'tmdb' is not turned on.",
        ),
        **error_response(
            ConflictError,
            detail="This item is already matched to a record from that source.",
        ),
    },
)
async def link_item_to_record(
    item_id: NodeId,
    provider: ProviderKey,
    payload: LinkItemRequest,
    use_case: Annotated[LinkItem, Depends(get_link_item_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ItemSourceLinkResponse:
    """Remember which record at a source this item is.

    The record is fetched first, so an id the source does not have is refused. Nothing
    on the item changes. An item already matched to that source is a conflict: unlink
    it first.
    """
    link = await use_case.handle(payload.to_command(item_id, provider), actor)
    return link_response(link)


@router.delete(
    "/items/{item_id}/links/{provider}",
    status_code=204,
    operation_id="unlink_item_from_record",
    responses={
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def unlink_item_from_record(
    item_id: NodeId,
    provider: ProviderKey,
    use_case: Annotated[UnlinkItem, Depends(get_unlink_item_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Forget which record at a source this item was matched to.

    The item is not changed. It works while the source is turned off, and an item with
    no link to it is not an error.
    """
    await use_case.handle(UnlinkItemCommand(item_id=item_id, provider=provider), actor)


@router.get(
    "/items/{item_id}/rejections",
    response_model=list[RejectedMatchResponse],
    operation_id="list_rejected_matches",
    responses={
        200: {"content": {"application/json": {"example": [REJECTED_MATCH_EXAMPLE]}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def list_rejected_matches(
    item_id: NodeId,
    use_case: Annotated[
        ListRejectedMatches, Depends(get_list_rejected_matches_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[RejectedMatchResponse]:
    """List the source records ruled out for this item, newest first."""
    found = await use_case.handle(ListRejectedMatchesQuery(item_id=item_id), actor)
    return [RejectedMatchResponse.from_domain(r) for r in found]


@router.post(
    "/items/{item_id}/rejections",
    response_model=RejectedMatchResponse,
    status_code=201,
    operation_id="reject_match",
    responses={
        201: {"content": {"application/json": {"example": REJECTED_MATCH_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item is not set up to be enriched from 'tmdb'.",
        ),
        **error_response(
            ConflictError,
            detail="The item is matched to this record. Unlink it first.",
        ),
    },
)
async def reject_match(
    item_id: NodeId,
    payload: RejectMatchRequest,
    use_case: Annotated[RejectMatch, Depends(get_reject_match_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> RejectedMatchResponse:
    """Say a record at a source is not this item, so it is not offered or matched again.

    Nothing is asked of the source. The record the item is matched to is a conflict:
    unlink it first. Ruling the same record out twice keeps the first.
    """
    rejection = await use_case.handle(payload.to_command(item_id), actor)
    return RejectedMatchResponse.from_domain(rejection)


@router.delete(
    "/items/{item_id}/rejections/{rejection_id}",
    status_code=204,
    operation_id="restore_match",
    responses={
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def restore_match(
    item_id: NodeId,
    rejection_id: Annotated[
        uuid.UUID, Path(description="Id of the rejection to take back.")
    ],
    use_case: Annotated[RestoreMatch, Depends(get_restore_match_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Take back ruling a record out, so it may be offered and matched again.

    A rejection that is already gone is not an error.
    """
    await use_case.handle(
        RestoreMatchCommand(item_id=item_id, rejection_id=rejection_id), actor
    )


@router.post(
    "/items/{item_id}/pictures/refresh",
    status_code=204,
    operation_id="refresh_source_pictures",
    responses={
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
    },
)
async def refresh_source_pictures(
    item_id: NodeId,
    use_case: Annotated[
        RefreshSourcePictures, Depends(get_refresh_source_pictures_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Remember the picture each of the item's matches offers, where none is kept yet.

    For a match made before pictures were remembered, so its card can show one. The
    source is read here; nothing from the client is trusted. A source that is off or
    cannot answer is skipped, and an item with nothing to fill in is not an error.
    """
    await use_case.handle(RefreshSourcePicturesCommand(item_id=item_id), actor)


@router.post(
    "/items/{item_id}/review",
    response_model=ReviewResponse,
    operation_id="review_item",
    responses={
        200: {"content": {"application/json": {"example": REVIEW_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item is not set up to be enriched from 'open_library'.",
        ),
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'open_library' is not turned on.",
        ),
        **error_response(
            ProviderUnavailableError,
            detail="The source could not be reached. Try again in a moment.",
        ),
    },
)
async def review_item(
    item_id: NodeId,
    payload: ReviewRequest,
    use_case: Annotated[ReviewItem, Depends(get_review_item_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ReviewResponse:
    """Preview what a record at a source would change on this item.

    Each field of the record is shown next to what the item holds, with the value that
    would be written, how it stands against the item and whether it is accepted by
    default. It is a `POST` because it asks an outside service. Nothing is written:
    the item and its link are unchanged.
    """
    review = await use_case.handle(payload.to_query(item_id), actor)
    return ReviewResponse.from_domain(review)


@router.post(
    "/items/{item_id}/comparison",
    response_model=CombinedReviewResponse,
    operation_id="compare_item_sources",
    responses={
        200: {"content": {"application/json": {"example": COMBINED_REVIEW_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item's type has no sources to enrich from.",
        ),
    },
)
async def compare_item_sources(
    item_id: NodeId,
    payload: CombinedReviewRequest,
    use_case: Annotated[ReviewAllSources, Depends(get_review_all_sources_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CombinedReviewResponse:
    """Preview what all of the item type's sources would change, side by side.

    Each item field is listed with what every source offers for it, whether they
    agree, and the value proposed, taken in the type's source order. A source that is
    off, unmatched or cannot be read is left out and says why. It is a `POST` because
    it asks outside services. Nothing is written.
    """
    review = await use_case.handle(payload.to_query(item_id), actor)
    return CombinedReviewResponse.from_domain(review)


@router.post(
    "/items/{item_id}/comparison/apply",
    response_model=ApplyComparisonResponse,
    operation_id="apply_item_comparison",
    responses={
        200: {"content": {"application/json": {"example": APPLY_COMPARISON_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item's type has no sources to enrich from.",
        ),
        **error_response(
            StaleVersionError, detail="This item has changed since you read it."
        ),
    },
)
async def apply_item_comparison(
    item_id: NodeId,
    payload: ApplyComparisonRequest,
    use_case: Annotated[ApplyAllSources, Depends(get_apply_all_sources_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ApplyComparisonResponse:
    """Write the values picked in a review of all of the item's sources.

    The sources are read again, and the item is written once, checked against the
    version from the review: if it has changed since, nothing is written and the
    answer is 409. Each source matched keeps what it gave, and the whole apply can be
    undone with the token returned.
    """
    result = await use_case.handle(payload.to_command(item_id), actor)
    return ApplyComparisonResponse.from_domain(result)


@router.post(
    "/items/{item_id}/enrich",
    response_model=EnrichNowResponse,
    operation_id="enrich_item",
    responses={
        200: {"content": {"application/json": {"example": ENRICH_NOW_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            SourceNotUsedError,
            detail="This item's type has no sources to enrich from.",
        ),
    },
)
async def enrich_item(
    item_id: NodeId,
    use_case: Annotated[EnrichNow, Depends(get_enrich_now_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EnrichNowResponse:
    """Fill the item's empty fields from every source that is certain, in one go.

    A source is certain when the item is matched to it or its shared ids find exactly
    one record, and its type has a saved mapping. Only fields the item leaves empty are
    written; where a source differs from a value already there, the field is listed in
    `skipped`. Sources that are not certain are listed in `review`. The whole go can be
    undone with the token returned.
    """
    result = await use_case.handle(EnrichNowCommand(item_id=item_id), actor)
    return EnrichNowResponse.from_domain(result)


@router.post(
    "/items/{item_id}/apply",
    response_model=ApplyReviewResponse,
    operation_id="apply_review",
    responses={
        200: {"content": {"application/json": {"example": APPLY_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            StaleVersionError,
            detail="This item has changed since you read it.",
        ),
        **error_response(
            StorageNotAllowedError,
            detail="'Film database' does not allow its values to be kept.",
        ),
        **error_response(
            ProviderDisabledError,
            detail="The enrichment source 'open_library' is not turned on.",
        ),
    },
)
async def apply_review(
    item_id: NodeId,
    payload: ApplyReviewRequest,
    use_case: Annotated[ApplyReview, Depends(get_apply_review_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ApplyReviewResponse:
    """Write the fields ticked in a review to the item.

    The record is fetched again and each value converted afresh. The item is written
    against the version from the review: if it has changed since, nothing is written
    and the answer is 409, so the review can be shown again. The item is matched to
    the record, a digest of each value applied is kept so a later review can tell
    the person's edits from the source's changes, and where each field went is
    remembered for the item's type. It needs permission to change the item.
    """
    result = await use_case.handle(payload.to_command(item_id), actor)
    return ApplyReviewResponse.from_domain(result)


@router.delete(
    "/items/{item_id}/sources/{provider}/fields/{target}",
    response_model=TakeBackResponse,
    operation_id="take_back_source_field",
    responses={
        200: {"content": {"application/json": {"example": TAKE_BACK_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(
            LinkNotFoundError, detail="This item is not matched to 'wikidata'."
        ),
        **error_response(
            NothingToTakeBackError,
            detail="This field no longer holds what the source gave.",
        ),
    },
)
async def take_back_source_field(
    item_id: NodeId,
    provider: Annotated[str, Path(description="Key of the source.")],
    target: Annotated[
        str,
        Path(
            max_length=200,
            description="The key of the item field to take back what the source gave.",
        ),
    ],
    use_case: Annotated[TakeBackField, Depends(get_take_back_field_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> TakeBackResponse:
    """Take back what one source gave one field, leaving everything else as it is.

    Deletes what the source gave the item's field `target`.

    Only while the field still holds what the source gave: a value the person has
    changed since is theirs, and the answer is 409. A list loses only the entries the
    source gave. The match forgets that the source gave the field, so the next review
    sees it as new. The `undo_id` returned puts the field and the match back, as an
    apply's does. A name cannot be taken back.
    """
    result = await use_case.handle(
        TakeBackFieldCommand(item_id=item_id, provider=provider, target=target), actor
    )
    return TakeBackResponse.from_domain(result)


@router.post(
    "/items/{item_id}/undo",
    response_model=UndoReviewResponse,
    operation_id="undo_review",
    responses={
        200: {"content": {"application/json": {"example": UNDO_EXAMPLE}}},
        **error_response(
            ItemNotFoundError, detail=f"Item {_TYPE_ID_EXAMPLE} not found"
        ),
        **error_response(UndoUnavailableError, detail="This can no longer be undone."),
        **error_response(
            StaleVersionError,
            detail="This item has changed since, so it was left alone.",
        ),
    },
)
async def undo_review(
    item_id: NodeId,
    payload: UndoReviewRequest,
    use_case: Annotated[UndoReview, Depends(get_undo_review_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> UndoReviewResponse:
    """Put an item back as it was before an apply.

    The `undo_id` the apply returned works once, within an hour, for the person and
    the item it was made for, and only while the item is still as the apply left it:
    if it has changed since, nothing is touched and the answer is 409. A match the
    apply made is removed, one it changed is put back. Where fields were remembered
    for the item's type is left as it is.
    """
    result = await use_case.handle(payload.to_command(item_id), actor)
    return UndoReviewResponse.from_domain(result)
