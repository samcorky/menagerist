"""What the app remembers for the signed-in person, under `/me/memory`."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.memory.adapters.api.dependencies import (
    get_get_my_memory_use_case,
    get_sync_memory_list_use_case,
)
from app.modules.memory.adapters.api.schemas import (
    MemoryEntryResponse,
    MemoryResponse,
    SyncMemoryListRequest,
)
from app.modules.memory.application.get_my_memory import GetMyMemory, GetMyMemoryQuery
from app.modules.memory.application.sync_memory_list import SyncMemoryList
from app.modules.memory.domain.errors import (
    InvalidMemoryEntryError,
    UnknownMemoryListError,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

router = APIRouter(
    prefix="/me/memory", tags=["Personal memory"], route_class=PermissionAwareRoute
)

_TOKEN = error_response(
    ForbiddenError, detail="An API token cannot read or change account memory."
)
_UNKNOWN = error_response(UnknownMemoryListError, detail="Unknown list: palette.nope")
_INVALID = error_response(
    InvalidMemoryEntryError, detail="Invalid entry for palette.searches: missing text"
)
_NO_STORE = "private, no-store"


@router.get(
    "",
    response_model=MemoryResponse,
    operation_id="get_my_memory",
    responses=_TOKEN,
)
async def get_my_memory(
    response: Response,
    use_case: Annotated[GetMyMemory, Depends(get_get_my_memory_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MemoryResponse:
    """Read every list the app remembers for you, newest first.

    Lists keep a few entries each (recent searches and results opened from the search
    popup, name suggestions you turned down), so this is small. An entry with `removed`
    set was forgotten; a device drops it.
    """
    response.headers["Cache-Control"] = _NO_STORE
    lists = await use_case.handle(GetMyMemoryQuery(), actor)
    return MemoryResponse(
        lists={
            key: [MemoryEntryResponse.from_domain(e) for e in entries]
            for key, entries in lists.items()
        }
    )


@router.post(
    "/{list_key}/sync",
    response_model=list[MemoryEntryResponse],
    operation_id="sync_my_memory_list",
    responses={**_TOKEN, **_UNKNOWN, **_INVALID},
)
async def sync_my_memory_list(
    list_key: Annotated[str, Path(description="The list, such as `palette.searches`.")],
    payload: SyncMemoryListRequest,
    response: Response,
    use_case: Annotated[SyncMemoryList, Depends(get_sync_memory_list_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[MemoryEntryResponse]:
    """Merge the entries a device holds into the list, and return the list.

    Each change is stamped with the server's time and the last to arrive wins, so a
    device with a wrong clock cannot put entries out of order. The list then keeps only
    its newest entries up to its limit, so it never grows past it. Entries are checked
    first: one that does not fit the list saves nothing.
    """
    response.headers["Cache-Control"] = _NO_STORE
    kept = await use_case.handle(payload.to_command(list_key), actor)
    return [MemoryEntryResponse.from_domain(e) for e in kept]
