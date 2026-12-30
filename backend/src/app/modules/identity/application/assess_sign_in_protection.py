"""Count what sign-in protection is holding locked, for the status page."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.identity.application.sign_in_locks import read_locks
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True, frozen=True)
class AssessSignInProtectionQuery:
    """The instant to judge locks against."""

    now: datetime


@dataclass(kw_only=True, frozen=True)
class SignInProtection:
    """Counts only: the locks are stored as hashes, so nothing here names anyone."""

    locked_accounts: int = 0
    # Locked sign-in names that match no account, which is what guessing looks like.
    unknown_names: int = 0
    locked_addresses: int = 0


class AssessSignInProtection(
    QueryHandler[IdentityRepos, AssessSignInProtectionQuery, SignInProtection]
):
    """Count locked accounts, unknown names and client addresses.

    The same rule as the Users page (`sign_in_locks`). Locked remembered browsers
    are not counted: they belong to an account that can still sign in from
    elsewhere.
    """

    access: ClassVar[Access] = System()

    async def _handle(
        self, request: AssessSignInProtectionQuery, actor: Actor
    ) -> SignInProtection:
        locks = await read_locks(self._repos, request.now)
        return SignInProtection(
            locked_accounts=locks.accounts.count,
            unknown_names=locks.unknown_names.count,
            locked_addresses=locks.addresses.count,
        )
