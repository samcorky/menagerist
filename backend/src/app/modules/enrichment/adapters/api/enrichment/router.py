from typing import Annotated

from fastapi import APIRouter, Depends

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.enrichment.adapters.api.dependencies import (
    get_list_enrichment_providers_use_case,
)
from app.modules.enrichment.adapters.api.enrichment.schemas import (
    PROVIDER_EXAMPLE,
    EnrichmentProviderResponse,
)
from app.modules.enrichment.application.list_enrichment_providers import (
    ListEnrichmentProviders,
    ListEnrichmentProvidersQuery,
)
from app.shared_kernel.actor import Actor

router = APIRouter(
    prefix="/enrichment", tags=["Enrichment"], route_class=PermissionAwareRoute
)


@router.get(
    "/providers",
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
