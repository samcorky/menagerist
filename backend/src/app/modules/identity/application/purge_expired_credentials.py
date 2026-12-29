from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.identity.ports.unit_of_work import IdentityUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True, frozen=True)
class PurgeExpiredCredentialsCommand:
    """The instant to judge expiry against, and the server's token rules.

    Where tokens may no longer never expire, each one that does is given the
    longest lifetime from `now`, so it stops in good time rather than at once.
    """

    now: datetime
    never_expires_allowed: bool = True
    token_max_lifetime: timedelta = timedelta(days=365)


@dataclass(kw_only=True, frozen=True)
class PurgeExpiredCredentialsResult:
    """How many expired sessions, API tokens and devices were removed."""

    sessions: int
    tokens: int
    devices: int
    tokens_limited: int = 0


class PurgeExpiredCredentials(
    CommandHandler[
        IdentityUnitOfWork,
        PurgeExpiredCredentialsCommand,
        PurgeExpiredCredentialsResult,
    ]
):
    """Remove sessions, API tokens and remembered devices past their expiry."""

    access: ClassVar[Access] = System()

    async def _handle(
        self, command: PurgeExpiredCredentialsCommand, actor: Actor
    ) -> PurgeExpiredCredentialsResult:
        async with self._uow as repos:
            limited = (
                0
                if command.never_expires_allowed
                else await repos.tokens.limit_never_expiring(
                    command.now, command.token_max_lifetime
                )
            )
            sessions = await repos.sessions.delete_expired(command.now)
            tokens = await repos.tokens.delete_expired(command.now)
            devices = await repos.devices.delete_expired(command.now)
            await self._uow.commit()
        logger.info(
            "expired credentials purged",
            sessions=sessions,
            tokens=tokens,
            devices=devices,
            tokens_limited=limited,
        )
        return PurgeExpiredCredentialsResult(
            sessions=sessions, tokens=tokens, devices=devices, tokens_limited=limited
        )
