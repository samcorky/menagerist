"""`identity token`: an account's personal access tokens, from the server's shell.

Each command acts as the named account, through the same use cases as the
account's own token page, so the same limits, permissions and history apply.
"""

import getpass
import os
import sys
import uuid  # noqa: TC003 - cyclopts reads the annotations at run time
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter

from app.modules.identity.adapters.cli import identity_app as _identity
from app.modules.identity.adapters.cli.rich_views import render_new_token, render_tokens
from app.platform.cli_output import Report
from app.shared_kernel.paging import MAX_PAGE_ROWS

if TYPE_CHECKING:
    from app.modules.identity.application.create_api_token import CreatedApiToken
    from app.modules.identity.domain.api_token import ApiToken
    from app.modules.identity.ports.unit_of_work import IdentityUnitOfWork
    from app.shared_kernel.actor import Actor

# `--grant a --grant b`: one value per flag, and no `--empty-grant`.
_ONE_PER_FLAG = Parameter(name="--grant", negative="", consume_multiple=False)

token_app = App(name="token", help="Manage an account's personal access tokens.")


async def _actor_for(uow: IdentityUnitOfWork, username: str) -> Actor:
    """The account as the actor its own token page would act as."""
    from app.shared_kernel.actor import Actor

    user = await _identity._find_user(uow, username)
    return Actor(id=user.id, roles=frozenset({user.role.value}))


def _read_account_password(*, from_stdin: bool) -> str:
    """The account's password, from standard input or a hidden prompt; never shown."""
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    return getpass.getpass("Account password: ")


def _reserve_file(path: Path) -> int:
    """Create `path` for the token, readable by its owner only; never overwrite."""
    try:
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        _identity._fail(f"{path} already exists; choose a new file.")
    except OSError as error:
        _identity._fail(f"Cannot create {path}: {error.strerror}.")


@token_app.command
def create(
    *,
    username: str,
    name: str,
    grant: Annotated[list[str], _ONE_PER_FLAG],
    expires_in_days: int | None = None,
    never_expires: Annotated[bool, Parameter(negative="")] = False,
    output_file: Path | None = None,
    password_stdin: Annotated[bool, Parameter(negative="")] = False,
) -> Report:
    """Create a token for an account and show it once.

    Asks for the account's password, as the app does. A wrong password counts
    towards the account's sign-in limit.

    Args:
        username: The account the token acts as.
        name: A name to recognise the token by.
        grant: A permission the token may use; give it once per permission.
        expires_in_days: Days until it stops working; the server's default if left out.
        never_expires: Make a token that never expires, where the server allows it.
        output_file: Write the token to this new file, readable only by its owner,
            instead of showing it.
        password_stdin: Read the password from standard input instead of asking.
    """
    password = _read_account_password(from_stdin=password_stdin)
    descriptor = None if output_file is None else _reserve_file(output_file)

    async def _create() -> CreatedApiToken:
        from app.modules.identity.adapters.api.dependencies import (
            get_api_token_generator,
            get_create_api_token_use_case,
            get_identity_settings_dep,
            get_sign_in_throttle,
        )
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.create_api_token import (
            CreateApiTokenCommand,
        )
        from app.platform.database import get_session_factory

        settings = get_identity_settings_dep()
        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            actor = await _actor_for(uow, username)
            use_case = get_create_api_token_use_case(
                uow,
                _identity._hasher(),
                get_api_token_generator(),
                get_sign_in_throttle(settings),
                settings,
                _identity._guard,
            )
            return await use_case.handle(
                CreateApiTokenCommand(
                    name=name,
                    password=password,
                    grants=frozenset(grant),
                    expires_in_days=expires_in_days,
                    never_expires=never_expires,
                ),
                actor,
            )

    try:
        created = _identity._run(_create())
    except BaseException:
        if descriptor is not None and output_file is not None:
            os.close(descriptor)
            output_file.unlink(missing_ok=True)
        raise
    summary: dict[str, object] = {
        "name": created.token.name,
        "id": created.token.id,
        "grants": sorted(created.token.grants),
        "expires_at": created.token.expires_at,
    }
    if descriptor is None:
        return Report(
            value={
                **summary,
                "token": created.plaintext,
                "message": "Copy the token now: it will not be shown again.",
            },
            rich=render_new_token,
        )
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(created.plaintext + "\n")
    return Report(
        value={**summary, "message": f"Token written to {output_file}."},
        rich=render_new_token,
    )


def _row(token: ApiToken) -> dict[str, object]:
    return {
        "name": token.name,
        "grants": ", ".join(sorted(token.grants)),
        "created_at": token.created_at,
        "last_used_at": token.last_used_at,
        "expires_at": token.expires_at or "never",
        "id": token.id,
    }


@token_app.command(name="list")
def list_tokens(*, username: str) -> Report:
    """List an account's tokens; the tokens themselves are never shown.

    Args:
        username: The account whose tokens to list.
    """

    async def _list() -> list[ApiToken]:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            build_identity_repos,
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.list_own_api_tokens import (
            ListOwnApiTokens,
            ListOwnApiTokensQuery,
        )
        from app.platform.database import get_session_factory

        async with get_session_factory()() as session:
            actor = await _actor_for(create_identity_uow_on_session(session), username)
            page = await ListOwnApiTokens(
                build_identity_repos(session), _identity._guard
            ).handle(ListOwnApiTokensQuery(limit=MAX_PAGE_ROWS), actor)
            return page.items

    rows = [_row(token) for token in _identity._run(_list())]
    title = f"Tokens for {username}"
    return Report(
        value=rows, title=title, empty="No tokens.", rich=render_tokens(title)
    )


@token_app.command
def revoke(*, username: str, id: uuid.UUID) -> dict[str, object]:
    """Revoke one of an account's tokens; it stops working at once.

    Args:
        username: The account the token belongs to.
        id: The token's id, from `identity token list`.
    """

    async def _revoke() -> None:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.revoke_own_api_token import (
            RevokeOwnApiToken,
            RevokeOwnApiTokenCommand,
        )
        from app.platform.database import get_session_factory

        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            actor = await _actor_for(uow, username)
            await RevokeOwnApiToken(uow, _identity._guard).handle(
                RevokeOwnApiTokenCommand(token_id=id), actor
            )

    _identity._run(_revoke())
    return {"message": f"Token {id} revoked."}
