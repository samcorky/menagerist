import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query
from starlette.requests import Request
from starlette.responses import Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.conditional_request import (
    ConditionalGetDep,
    ConditionalPatchDep,
)
from app.entrypoints.api.shared.http.http_headers import (
    conditional_get_responses,
    conditional_patch_responses,
    paging_responses,
    set_page_headers,
)
from app.entrypoints.api.shared.http.parameters import (
    NewestFirstPageParams,
    PresetId,
    SearchPageParams,
)
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.presets.adapters.api.dependencies import (
    get_create_preset_use_case,
    get_delete_preset_use_case,
    get_get_preset_use_case,
    get_list_preset_history_use_case,
    get_list_presets_use_case,
    get_undo_preset_change_use_case,
    get_update_preset_use_case,
)
from app.modules.presets.adapters.api.preset.schemas import (
    CreatePresetRequest,
    PresetHistoryEntryResponse,
    PresetResponse,
    PresetUndoRequest,
    PresetUndoResponse,
    UpdatePresetRequest,
)
from app.modules.presets.application.create_preset import CreatePreset
from app.modules.presets.application.delete_preset import (
    DeletePreset,
    DeletePresetCommand,
)
from app.modules.presets.application.get_preset import GetPreset, GetPresetQuery
from app.modules.presets.application.list_preset_history import (
    ListPresetHistory,
    ListPresetHistoryQuery,
    PresetHistorySort,
)
from app.modules.presets.application.list_presets import (
    ListPresets,
    ListPresetsQuery,
    PresetSort,
)
from app.modules.presets.application.undo_preset_change import (
    UndoPresetChange,
    UndoPresetChangeCommand,
)
from app.modules.presets.application.update_preset import UpdatePreset
from app.modules.presets.domain.errors import (
    HistoryEntryNotFoundError,
    InvalidPresetDefinitionError,
    NotUndoableError,
    PresetInUseError,
    PresetNotFoundError,
)
from app.shared_kernel.actor import Actor

router = APIRouter(
    prefix="/presets", tags=["Presets"], route_class=PermissionAwareRoute
)

_NOT_FOUND = error_response(
    PresetNotFoundError, detail="Preset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30 not found"
)
_INVALID_DEFINITION = error_response(
    InvalidPresetDefinitionError, detail="a field preset needs a 'property' object"
)


@router.post(
    "",
    response_model=PresetResponse,
    status_code=201,
    operation_id="create_preset",
    responses=_INVALID_DEFINITION,
)
async def create_preset(
    payload: CreatePresetRequest,
    use_case: Annotated[CreatePreset, Depends(get_create_preset_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> PresetResponse:
    """Save a new preset (a saved field, field group or list)."""
    preset = await use_case.handle(payload.to_command(), actor)
    return PresetResponse.from_domain(preset)


@router.get(
    "/{preset_id}",
    response_model=PresetResponse,
    operation_id="get_preset",
    responses={**conditional_get_responses(), **_NOT_FOUND},
)
async def get_preset(
    preset_id: PresetId,
    use_case: Annotated[GetPreset, Depends(get_get_preset_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalGetDep,
) -> PresetResponse | Response:
    """Fetch a single preset by id."""
    preset = await use_case.handle(GetPresetQuery(preset_id=preset_id), actor)
    if earlier := cond.check_get(preset):
        return earlier
    return PresetResponse.from_domain(preset)


@router.post(
    "/{preset_id}/history/{history_entry_id}/undo",
    response_model=PresetUndoResponse,
    operation_id="undo_preset_change",
    responses={
        **error_response(HistoryEntryNotFoundError, detail="History entry not found"),
        **error_response(
            NotUndoableError, detail="Only a change to a saved field can be undone"
        ),
        **_NOT_FOUND,
    },
)
async def undo_preset_change(
    preset_id: PresetId,
    history_entry_id: Annotated[uuid.UUID, Path(description="The history entry's id.")],
    use_case: Annotated[UndoPresetChange, Depends(get_undo_preset_change_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    body: Annotated[PresetUndoRequest, Body()] = PresetUndoRequest(),
) -> PresetUndoResponse:
    """Put back what an earlier change to this saved field changed, where it stands.

    The undo is a new change that names the one it undoes. A field that has changed
    again since is left alone and listed under `skipped`.
    """
    outcome = await use_case.handle(
        UndoPresetChangeCommand(
            preset_id=preset_id,
            entry_id=history_entry_id,
            fields=None if body.fields is None else tuple(body.fields),
        ),
        actor,
    )
    return PresetUndoResponse.from_domain(outcome)


@router.get(
    "/{preset_id}/history",
    response_model=list[PresetHistoryEntryResponse],
    operation_id="list_preset_history",
    responses={**paging_responses("Changes"), **_NOT_FOUND},
)
async def list_preset_history(
    preset_id: PresetId,
    use_case: Annotated[ListPresetHistory, Depends(get_list_preset_history_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[NewestFirstPageParams[PresetHistorySort], Query()],
) -> list[PresetHistoryEntryResponse]:
    """List the changes made to a saved field, group or list, newest first."""
    result = await use_case.handle(
        ListPresetHistoryQuery(
            preset_id=preset_id,
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [PresetHistoryEntryResponse.from_domain(e) for e in result.items]


@router.get(
    "",
    response_model=list[PresetResponse],
    operation_id="list_presets",
    responses={**paging_responses("Saved fields")},
)
async def list_presets(
    use_case: Annotated[ListPresets, Depends(get_list_presets_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[PresetSort], Query()],
    kind: Annotated[
        str | None, Query(description="Keep saved fields of this field type.")
    ] = None,
) -> list[PresetResponse]:
    """List presets, by id unless sorted, optionally by kind or a label search."""
    result = await use_case.handle(
        ListPresetsQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            kind=kind,
            q=page.q,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [PresetResponse.from_domain(p) for p in result.items]


@router.patch(
    "/{preset_id}",
    response_model=PresetResponse,
    operation_id="update_preset",
    responses={
        **conditional_patch_responses(),
        **_NOT_FOUND,
        **_INVALID_DEFINITION,
    },
)
async def update_preset(
    preset_id: PresetId,
    payload: UpdatePresetRequest,
    get_usecase: Annotated[GetPreset, Depends(get_get_preset_use_case)],
    update_usecase: Annotated[UpdatePreset, Depends(get_update_preset_use_case)],
    cond: ConditionalPatchDep,
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> PresetResponse | Response:
    """Update a preset's editable fields. Setting `definition` bumps `version`."""
    current = await get_usecase.handle(GetPresetQuery(preset_id=preset_id), actor)
    if earlier := cond.check_patch(current):
        return earlier
    preset = await update_usecase.handle(payload.to_command(preset_id), actor)
    cond.set_response_etag(preset)
    return PresetResponse.from_domain(preset)


@router.delete(
    "/{preset_id}",
    status_code=204,
    operation_id="delete_preset",
    responses={
        **_NOT_FOUND,
        **error_response(
            PresetInUseError,
            detail="Used by Record, Book. Remove it from those types first.",
        ),
    },
)
async def delete_preset(
    preset_id: PresetId,
    use_case: Annotated[DeletePreset, Depends(get_delete_preset_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Soft-delete a preset."""
    await use_case.handle(DeletePresetCommand(preset_id=preset_id), actor)
