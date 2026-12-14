"""Saved areas: keep one, list them, read its outline, rename or delete it."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.graph.adapters.api.dependencies import (
    get_create_area_use_case,
    get_delete_area_use_case,
    get_get_area_use_case,
    get_list_areas_use_case,
    get_rename_area_use_case,
)
from app.modules.graph.application.create_area import CreateArea, CreateAreaCommand
from app.modules.graph.application.delete_area import DeleteArea, DeleteAreaCommand
from app.modules.graph.application.get_area import GetArea, GetAreaQuery
from app.modules.graph.application.list_areas import ListAreas, ListAreasQuery
from app.modules.graph.application.rename_area import RenameArea, RenameAreaCommand
from app.modules.graph.domain.area import (
    MAX_AREA_NAME,
    Area,
    AreaLimitError,
    AreaNotFoundError,
)
from app.platform.request_model import RequestModel
from app.shared_kernel.actor import Actor
from app.shared_kernel.outline import MAX_OUTLINE_POINTS

router = APIRouter(
    prefix="/places/areas", tags=["Places"], route_class=PermissionAwareRoute
)

_EXAMPLE_ID = "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"
_OUTLINE = (
    "Polygons of rings of [longitude, latitude] corners, each ring ending where it "
    + "began. A polygon's first ring is its edge and the rest are holes in it. A point "
    + "is inside the area when it is inside any polygon, so they may overlap."
)
_NOT_FOUND = error_response(AreaNotFoundError, detail=f"Area {_EXAMPLE_ID} not found")

AreaId = Annotated[uuid.UUID, Path(description="The id of the area.")]


class CreateAreaRequest(RequestModel):
    """A name and an outline, such as one a lookup found."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "New Forest",
                    "outline": [
                        [[[-1.8, 50.7], [-1.3, 50.7], [-1.3, 51.0], [-1.8, 50.7]]]
                    ],
                }
            ]
        }
    )

    name: Annotated[
        str, Field(description="What to call it.", max_length=MAX_AREA_NAME)
    ]
    outline: Annotated[
        list[list[list[tuple[float, float]]]],
        Field(description=_OUTLINE, max_length=MAX_OUTLINE_POINTS),
    ]


class UpdateAreaRequest(RequestModel):
    """What to change about an area. An omitted field is left as it is."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"name": "Top field"}]})

    name: Annotated[
        str | None,
        Field(description="What to call it.", max_length=MAX_AREA_NAME),
    ] = None


class AreaSummaryResponse(BaseModel):
    """A saved area, without its outline."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"id": _EXAMPLE_ID, "name": "New Forest"}]}
    )

    id: Annotated[uuid.UUID, Field(description="The id of the area.")]
    name: Annotated[str, Field(description="What it is called.")]


class AreaDetailResponse(BaseModel):
    """A saved area with its outline."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": _EXAMPLE_ID,
                    "name": "New Forest",
                    "outline": [
                        [[[-1.8, 50.7], [-1.3, 50.7], [-1.3, 51.0], [-1.8, 50.7]]]
                    ],
                }
            ]
        }
    )

    id: Annotated[uuid.UUID, Field(description="The id of the area.")]
    name: Annotated[str, Field(description="What it is called.")]
    outline: Annotated[
        list[list[list[tuple[float, float]]]], Field(description=_OUTLINE)
    ]


def _detail(area: Area) -> AreaDetailResponse:
    outline = [[list(ring) for ring in polygon] for polygon in area.outline]
    return AreaDetailResponse(id=area.id, name=area.name, outline=outline)


@router.get("", summary="List saved areas", operation_id="list_areas")
async def list_areas(
    use_case: Annotated[ListAreas, Depends(get_list_areas_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[AreaSummaryResponse]:
    """The caller's areas, by name."""
    areas = await use_case.handle(ListAreasQuery(), actor)
    return [AreaSummaryResponse(id=a.id, name=a.name) for a in areas]


@router.post(
    "",
    status_code=201,
    summary="Save an area",
    operation_id="create_area",
    responses=error_response(
        AreaLimitError, detail="You can keep up to 200 areas. Delete one first."
    ),
)
async def create_area(
    payload: CreateAreaRequest,
    use_case: Annotated[CreateArea, Depends(get_create_area_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AreaDetailResponse:
    """Keep an outline under a name."""
    outline = tuple(
        tuple(tuple(ring) for ring in polygon) for polygon in payload.outline
    )
    command = CreateAreaCommand(name=payload.name, outline=outline)
    return _detail(await use_case.handle(command, actor))


@router.get(
    "/{area_id}",
    summary="Read a saved area",
    operation_id="get_area",
    responses=_NOT_FOUND,
)
async def get_area(
    area_id: AreaId,
    use_case: Annotated[GetArea, Depends(get_get_area_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AreaDetailResponse:
    """One area with its outline."""
    return _detail(await use_case.handle(GetAreaQuery(area_id=area_id), actor))


@router.patch(
    "/{area_id}",
    summary="Rename a saved area",
    operation_id="rename_area",
    responses=_NOT_FOUND,
)
async def rename_area(
    area_id: AreaId,
    payload: UpdateAreaRequest,
    use_case: Annotated[RenameArea, Depends(get_rename_area_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AreaDetailResponse:
    """Call it something else; searches that use it carry on doing so."""
    command = RenameAreaCommand(area_id=area_id, name=payload.name)
    return _detail(await use_case.handle(command, actor))


@router.delete(
    "/{area_id}",
    status_code=204,
    summary="Delete a saved area",
    operation_id="delete_area",
    responses=_NOT_FOUND,
)
async def delete_area(
    area_id: AreaId,
    use_case: Annotated[DeleteArea, Depends(get_delete_area_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Forget it; searches that named it then match nothing."""
    await use_case.handle(DeleteAreaCommand(area_id=area_id), actor)
