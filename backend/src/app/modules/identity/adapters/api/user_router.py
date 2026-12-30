from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.entrypoints.api.shared.http.http_headers import (
    paging_responses,
    set_page_headers,
)
from app.entrypoints.api.shared.http.parameters import SearchPageParams, UserId
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.identity.adapters.api.dependencies import (
    get_active_identity_actor,
    get_create_user_use_case,
    get_get_sign_in_locks_use_case,
    get_list_users_use_case,
    get_reset_password_use_case,
    get_unlock_user_use_case,
    get_update_user_use_case,
)
from app.modules.identity.adapters.api.schemas import (
    CreateUserRequest,
    ResetPasswordRequest,
    SignInLocksResponse,
    UpdateUserRequest,
    UserResponse,
)
from app.modules.identity.application.create_user import CreateUser
from app.modules.identity.application.list_users import (
    ListUsers,
    ListUsersQuery,
    UserSort,
)
from app.modules.identity.application.reset_password import ResetPassword
from app.modules.identity.application.sign_in_locks import (
    GetSignInLocks,
    GetSignInLocksQuery,
)
from app.modules.identity.application.unlock_user import UnlockUser, UnlockUserCommand
from app.modules.identity.application.update_user import UpdateUser
from app.modules.identity.domain.errors import (
    InvalidPasswordError,
    LastAdministratorError,
    SessionRequiredError,
    UsernameTakenError,
    UserNotFoundError,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

router = APIRouter(prefix="/users", tags=["Users"], route_class=PermissionAwareRoute)

_ADMIN_ONLY = {
    **error_response(SessionRequiredError, detail="Sign in to continue."),
    **error_response(ForbiddenError, detail="You do not have permission to do that."),
}
_NOT_FOUND = error_response(UserNotFoundError, detail="That account does not exist.")


@router.get(
    "",
    response_model=list[UserResponse],
    operation_id="list_users",
    responses={**_ADMIN_ONLY, **paging_responses("Accounts")},
)
async def list_users(
    request: Request,
    response: Response,
    use_case: Annotated[ListUsers, Depends(get_list_users_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
    page: Annotated[SearchPageParams[UserSort], Query()],
    locked: Annotated[
        bool | None,
        Query(
            description="Only the accounts locked out of signing in (true), only "
            + "the others (false), or every account (left out)."
        ),
    ] = None,
) -> list[UserResponse]:
    """List every account, by username unless sorted. Administrators only.

    An account is locked while too many failed sign-ins or password checks are
    counted against it; `locked_until` says when that ends.
    """
    result = await use_case.handle(
        ListUsersQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            q=page.q,
            locked=locked,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [UserResponse.from_listing(listing) for listing in result.items]


@router.get(
    "/locks",
    response_model=SignInLocksResponse,
    operation_id="get_sign_in_locks",
    responses={**_ADMIN_ONLY},
)
async def get_sign_in_locks(
    use_case: Annotated[GetSignInLocks, Depends(get_get_sign_in_locks_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
) -> SignInLocksResponse:
    """Count every sign-in lock in force now. Administrators only.

    Locked accounts, and the locks that belong to no account: sign-in names that
    match none (what guessing usernames looks like), client addresses and
    remembered browsers. Each is stored only as a hash, so this gives counts and
    when the locks end, never an address or a name. Unlocking an account does not
    lift an address or browser lock; those end on their own.
    """
    return SignInLocksResponse.from_domain(
        await use_case.handle(GetSignInLocksQuery(), actor)
    )


@router.post(
    "",
    response_model=UserResponse,
    status_code=201,
    operation_id="create_user",
    responses={
        **_ADMIN_ONLY,
        **error_response(UsernameTakenError, detail="That username is already taken."),
        **error_response(
            InvalidPasswordError, detail="A password must be 10 to 128 characters."
        ),
    },
)
async def create_user(
    payload: CreateUserRequest,
    use_case: Annotated[CreateUser, Depends(get_create_user_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
) -> UserResponse:
    """Create an account whose initial password must be changed at first sign-in."""
    user = await use_case.handle(payload.to_command(), actor)
    return UserResponse.from_domain(user)


@router.patch(
    "/{user_id}",
    response_model=UserResponse,
    operation_id="update_user",
    responses={
        **_ADMIN_ONLY,
        **_NOT_FOUND,
        **error_response(
            LastAdministratorError,
            detail="There must always be at least one active administrator.",
        ),
    },
)
async def update_user(
    user_id: UserId,
    payload: UpdateUserRequest,
    use_case: Annotated[UpdateUser, Depends(get_update_user_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
) -> UserResponse:
    """Rename, change the role of, disable or enable an account."""
    listing = await use_case.handle(payload.to_command(user_id), actor)
    return UserResponse.from_listing(listing)


@router.post(
    "/{user_id}/password",
    status_code=204,
    operation_id="reset_user_password",
    responses={
        **_ADMIN_ONLY,
        **_NOT_FOUND,
        **error_response(
            InvalidPasswordError, detail="A password must be 10 to 128 characters."
        ),
    },
)
async def reset_user_password(
    user_id: UserId,
    payload: ResetPasswordRequest,
    use_case: Annotated[ResetPassword, Depends(get_reset_password_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
) -> None:
    """Set a new initial password, end the account's sessions and require a change."""
    await use_case.handle(payload.to_command(user_id), actor)


@router.post(
    "/{user_id}/unlock",
    status_code=204,
    operation_id="unlock_user",
    responses={**_ADMIN_ONLY, **_NOT_FOUND},
)
async def unlock_user(
    user_id: UserId,
    use_case: Annotated[UnlockUser, Depends(get_unlock_user_use_case)],
    actor: Annotated[Actor, Depends(get_active_identity_actor)],
) -> None:
    """Lift an account's sign-in lockout. Safe to repeat; the account stays as it is."""
    await use_case.handle(UnlockUserCommand(user_id=user_id), actor)
