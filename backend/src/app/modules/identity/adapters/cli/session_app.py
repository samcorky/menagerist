"""`identity session`: who is signed in, and ending sessions, from the server's shell.

The same use cases as the admin Sessions page, run as the system actor.
"""

import uuid
from typing import TYPE_CHECKING

from cyclopts import App

from app.modules.identity.adapters.cli import identity_app as _identity
from app.modules.identity.adapters.cli.rich_views import render_sessions
from app.platform.cli_output import Report
from app.shared_kernel.paging import MAX_PAGE_ROWS

if TYPE_CHECKING:
    from app.modules.identity.application.session_listing import SessionListing
    from app.modules.identity.ports.unit_of_work import IdentityRepos

session_app = App(name="session", help="List and end sign-in sessions.")

# `RevokeSession` refuses the caller's own session; the shell has none.
_NO_CURRENT_SESSION = uuid.UUID(int=0)


async def _listings(
    repos: IdentityRepos, user_id: uuid.UUID | None
) -> list[SessionListing]:
    from app.modules.identity.adapters.api.dependencies import (
        get_identity_settings_dep,
        get_list_sessions_use_case,
    )
    from app.modules.identity.application.list_sessions import ListSessionsQuery
    from app.shared_kernel.actor import SYSTEM_ACTOR

    use_case = get_list_sessions_use_case(
        repos, _identity._guard, get_identity_settings_dep()
    )
    page = await use_case.handle(
        ListSessionsQuery(limit=MAX_PAGE_ROWS, user_id=user_id), SYSTEM_ACTOR
    )
    return page.items


@session_app.command(name="list")
def list_sessions(*, username: str | None = None) -> Report:
    """List active sessions, of every account or of one; never a session token.

    Args:
        username: Only this account's sessions.
    """

    async def _list() -> list[SessionListing]:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            build_identity_repos,
            create_identity_uow_on_session,
        )
        from app.platform.database import get_session_factory

        async with get_session_factory()() as session:
            user_id = None
            if username is not None:
                uow = create_identity_uow_on_session(session)
                user_id = (await _identity._find_user(uow, username)).id
            return await _listings(build_identity_repos(session), user_id)

    rows = [
        {
            "username": item.username,
            "device": item.device_name,
            "address": item.session.client_ip,
            "started_at": item.session.created_at,
            "last_seen_at": item.session.last_seen_at,
            "id": item.session.id,
        }
        for item in _identity._run(_list())
    ]
    title = "Sessions" if username is None else f"Sessions for {username}"
    return Report(
        value=rows,
        title=title,
        empty="No active sessions.",
        rich=render_sessions(title),
    )


@session_app.command
def end(*, username: str, id: uuid.UUID | None = None) -> dict[str, object]:
    """End one of an account's sessions, or all of them.

    Args:
        username: The account whose sessions to end.
        id: Only this session, from `identity session list`.
    """

    async def _end() -> int:
        from app.modules.identity.adapters.persistence.unit_of_work import (
            build_identity_repos,
            create_identity_uow_on_session,
        )
        from app.modules.identity.application.revoke_session import (
            RevokeSession,
            RevokeSessionCommand,
        )
        from app.modules.identity.domain.errors import SessionNotFoundError
        from app.platform.database import get_session_factory
        from app.shared_kernel.actor import SYSTEM_ACTOR

        async with get_session_factory()() as session:
            uow = create_identity_uow_on_session(session)
            user = await _identity._find_user(uow, username)
            ids = [
                item.session.id
                for item in await _listings(build_identity_repos(session), user.id)
            ]
            if id is not None:
                if id not in ids:
                    raise SessionNotFoundError(f"Session {id} not found.")
                ids = [id]
            revoke = RevokeSession(uow, _identity._guard)
            for session_id in ids:
                await revoke.handle(
                    RevokeSessionCommand(
                        session_id=session_id, current_session_id=_NO_CURRENT_SESSION
                    ),
                    SYSTEM_ACTOR,
                )
            return len(ids)

    ended = _identity._run(_end())
    noun = "session" if ended == 1 else "sessions"
    return {"message": f"Ended {ended} {noun} for '{username}'."}
