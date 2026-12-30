import getpass
import sys
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Annotated, Any, Literal, NoReturn

import structlog
from cyclopts import App, Parameter

from app.modules.identity.adapters.claim.unwired_existing_data_claim import (
    UnwiredExistingDataClaim,
)
from app.platform.cli_output import Report
from app.platform.config import get_identity_cli_settings
from app.platform.units import duration_of
from app.shared_kernel.access_guard import DenyAllAccessGuard
from app.shared_kernel.errors import DomainError
from app.shared_kernel.paging import MAX_PAGE_ROWS

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.identity.application.user_listing import UserListing
    from app.modules.identity.domain.user import Role, User
    from app.modules.identity.ports.existing_data_claim import ExistingDataClaim
    from app.modules.identity.ports.password_hasher import PasswordHasher
    from app.modules.identity.ports.unit_of_work import IdentityUnitOfWork
    from app.shared_kernel.access_guard import AccessGuard

logger = structlog.get_logger(__name__)

identity_app = App(
    name="identity", help="Manage accounts, their sessions and their access tokens."
)
account_app = App(name="account", help="Manage accounts.")
identity_app.command(account_app)


_guard: AccessGuard = DenyAllAccessGuard()


def use_access_guard(guard: AccessGuard) -> None:
    """Choose the guard the commands check the system actor against."""
    global _guard
    _guard = guard


ClaimBuilder = Callable[["AsyncSession"], "ExistingDataClaim"]


def _no_claim(_session: AsyncSession) -> ExistingDataClaim:
    return UnwiredExistingDataClaim()


_claim_builder: ClaimBuilder = _no_claim


def use_existing_data_claim(builder: ClaimBuilder) -> None:
    """Choose how first-run setup claims existing content (wired by the entrypoint).

    Identity cannot import the modules that own that content, so the CLI
    entrypoint supplies a builder that runs on the setup session.
    """
    global _claim_builder
    _claim_builder = builder


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def _read_password(*, use_settings: bool = True) -> str:
    """Read the password from settings (env or secret file) or a hidden prompt.

    With `use_settings` false it always prompts. Never printed or logged.
    """
    configured = get_identity_cli_settings().initial_password if use_settings else None
    if configured is not None and configured.get_secret_value():
        return configured.get_secret_value()
    first = getpass.getpass("Password: ")
    if getpass.getpass("Confirm password: ") != first:
        _fail("The passwords do not match.")
    return first


def _run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a use case, turning a refusal into a plain message and exit code 1."""
    from app.platform.database import run_async

    try:
        return run_async(coroutine)
    except DomainError as error:
        _fail(str(error))


def _hasher() -> PasswordHasher:
    from app.modules.identity.adapters.api.dependencies import get_password_hasher

    return get_password_hasher()


@account_app.command(name="create")
def create_account(
    *,
    username: str,
    role: Literal["member", "admin"] = "member",
    display_name: str | None = None,
) -> dict[str, object]:
    """Create an account.

    With no accounts yet this is first-run setup, which needs `--role admin`: it
    also hands existing content to the new administrator. Otherwise it adds an
    account with that role, who must change the initial password at first sign-in.

    Args:
        username: Username for the new account.
        role: `member` or `admin`.
        display_name: Name shown in the app; defaults to the username.
    """
    password = _read_password()
    name = display_name or username

    async def _create() -> str:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.adapters.security.session_token_generator import (
            SecretsSessionTokenGenerator,
        )
        from app.modules.identity.application.create_user import (
            CreateUser,
            CreateUserCommand,
        )
        from app.modules.identity.application.setup_first_admin import (
            SetupFirstAdmin,
            SetupFirstAdminCommand,
        )
        from app.modules.identity.domain.user import Role
        from app.platform.config import get_identity_settings
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import ANONYMOUS_ACTOR, SYSTEM_ACTOR

        hasher = _hasher()
        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            async with uow as repos:
                first_run = await repos.users.count() == 0
            if first_run and role != "admin":
                _fail(
                    "There are no accounts yet: the first must be an administrator "
                    + "(--role admin)."
                )
            if not first_run:
                user = await CreateUser(uow, _guard, hasher).handle(
                    CreateUserCommand(
                        username=username,
                        display_name=name,
                        password=password,
                        role=Role(role),
                    ),
                    SYSTEM_ACTOR,
                )
                kind = "administrator" if user.role is Role.ADMIN else "member"
                return (
                    f"Created {kind} '{user.username}'. "
                    + "They must change the password at first sign-in."
                )
            ttl = duration_of(get_identity_settings().session_ttl)
            result = await SetupFirstAdmin(
                uow,
                _guard,
                hasher,
                SecretsSessionTokenGenerator(),
                _claim_builder(session),
                session_ttl=ttl,
                device_ttl=duration_of(get_identity_settings().device_ttl),
            ).handle(
                SetupFirstAdminCommand(
                    username=username, display_name=name, password=password
                ),
                ANONYMOUS_ACTOR,
            )
            claimed = ", ".join(
                f"{count} {kind}" for kind, count in result.claim.counts.items()
            )
            suffix = f" They now own: {claimed}." if claimed else ""
            return f"Created administrator '{result.user.username}'.{suffix}"

    return {"message": _run(_create())}


@account_app.command
def reset_password(
    *,
    username: str,
    from_settings: Annotated[
        bool, Parameter(name="--from-settings", negative="")
    ] = False,
) -> dict[str, object]:
    """Give an account a new initial password and end its sessions.

    Always asks for the password (hidden, confirmed) unless `--from-settings`
    is given, so a bootstrap password left in the environment or a secret file
    is never applied to an account by accident.

    Args:
        username: Username of the account to reset.
        from_settings: Read the password from
            MENAGERIST_IDENTITY_INITIAL_PASSWORD or the
            secret file instead of prompting.
    """
    password = _read_password(use_settings=from_settings)

    async def _reset() -> str:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.reset_password import (
            ResetPassword,
            ResetPasswordCommand,
        )
        from app.modules.identity.domain.errors import UserNotFoundError
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import SYSTEM_ACTOR

        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            async with uow as repos:
                user = await repos.users.get_by_username(username)
            if user is None:
                raise UserNotFoundError("That account does not exist.")
            await ResetPassword(uow, _guard, _hasher()).handle(
                ResetPasswordCommand(user_id=user.id, password=password),
                SYSTEM_ACTOR,
            )
            return (
                f"Password reset for '{user.username}'. "
                + "They must change it at next sign-in."
            )

    return {"message": _run(_reset())}


async def _find_user(uow: IdentityUnitOfWork, username: str) -> User:
    from app.modules.identity.domain.errors import UserNotFoundError

    async with uow as repos:
        user = await repos.users.get_by_username(username)
    if user is None:
        raise UserNotFoundError("That account does not exist.")
    return user


@account_app.command
def set_display_name(*, username: str, display_name: str) -> dict[str, object]:
    """Change the name an account is shown as.

    Args:
        username: Username of the account.
        display_name: The new display name.
    """

    async def _rename() -> str:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.update_user import (
            UpdateUser,
            UpdateUserCommand,
        )
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import SYSTEM_ACTOR

        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            user = await _find_user(uow, username)
            updated = await UpdateUser(uow, _guard).handle(
                UpdateUserCommand(user_id=user.id, display_name=display_name),
                SYSTEM_ACTOR,
            )
            name = updated.user.display_name
            return f"Display name for '{user.username}' is now '{name}'."

    return {"message": _run(_rename())}


@account_app.command
def unlock(*, username: str) -> dict[str, object]:
    """Lift an account's sign-in lockout (it stays enabled or disabled as it was).

    Args:
        username: Username of the account to unlock.
    """

    async def _unlock() -> str:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.unlock_user import (
            UnlockUser,
            UnlockUserCommand,
        )
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import SYSTEM_ACTOR

        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            user = await _find_user(uow, username)
            await UnlockUser(uow, _guard).handle(
                UnlockUserCommand(user_id=user.id), SYSTEM_ACTOR
            )
            return f"Sign-in lockout cleared for '{user.username}'."

    return {"message": _run(_unlock())}


async def _update(
    username: str, *, role: Role | None = None, disabled: bool | None = None
) -> UserListing:
    """Apply `UpdateUser` to the named account, as the admin Users page does."""
    from app.modules.identity.adapters.persistence.unit_of_work import (
        create_identity_uow_on_session,
    )
    from app.modules.identity.application.update_user import (
        UpdateUser,
        UpdateUserCommand,
    )
    from app.platform.database import get_session_factory
    from app.shared_kernel.actor import SYSTEM_ACTOR

    async with get_session_factory()() as session:
        uow = create_identity_uow_on_session(session)
        user = await _find_user(uow, username)
        return await UpdateUser(uow, _guard).handle(
            UpdateUserCommand(user_id=user.id, role=role, disabled=disabled),
            SYSTEM_ACTOR,
        )


@account_app.command
def set_role(*, username: str, role: Literal["member", "admin"]) -> dict[str, object]:
    """Make an account a member or an administrator.

    There must always be at least one active administrator.

    Args:
        username: Username of the account.
        role: `member` or `admin`.
    """
    from app.modules.identity.domain.user import Role

    updated = _run(_update(username, role=Role(role)))
    return {"message": f"'{updated.user.username}' is now {updated.user.role.value}."}


@account_app.command
def disable(*, username: str) -> dict[str, object]:
    """Stop an account signing in, and end its sessions.

    Args:
        username: Username of the account.
    """
    updated = _run(_update(username, disabled=True))
    return {"message": f"'{updated.user.username}' is disabled; its sessions ended."}


@account_app.command
def enable(*, username: str) -> dict[str, object]:
    """Let a disabled account sign in again.

    Args:
        username: Username of the account.
    """
    updated = _run(_update(username, disabled=False))
    return {"message": f"'{updated.user.username}' is enabled."}


def _local(moment: datetime | None) -> str:
    return "never" if moment is None else moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


@account_app.command(name="list")
def list_accounts(*, locked: bool = False) -> Report:
    """List every account: username, display name, role, status and last sign-in.

    Args:
        locked: Only the accounts locked out of signing in.
    """

    async def _list() -> list[UserListing]:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            build_identity_repos,
        )
        from app.modules.identity.application.list_users import (
            ListUsers,
            ListUsersQuery,
        )
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import SYSTEM_ACTOR

        async with get_session_factory()() as session:
            page = await ListUsers(build_identity_repos(session), _guard).handle(
                ListUsersQuery(limit=MAX_PAGE_ROWS, locked=locked or None),
                SYSTEM_ACTOR,
            )
            return page.items

    rows = [
        {
            "username": item.user.username,
            "display_name": item.user.display_name,
            "role": item.user.role.value,
            "status": "disabled" if item.user.disabled else "active",
            "last_login_at": item.user.last_login_at,
            "locked_until": item.locked_until,
            "id": item.user.id,
        }
        for item in _run(_list())
    ]
    from app.modules.identity.adapters.cli.rich_views import (
        render_accounts,
        render_locked_accounts,
    )

    return Report(
        value=rows,
        title="Locked accounts" if locked else "Accounts",
        empty="No locked accounts." if locked else "No accounts yet.",
        rich=render_locked_accounts if locked else render_accounts,
    )
