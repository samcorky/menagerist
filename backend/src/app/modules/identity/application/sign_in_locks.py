"""What sign-in protection holds locked now, and the one rule for a locked account.

The counters are stored as hashes, so a lock that belongs to no account can only
be counted, never named. An account is locked while either of its counters is:
its username's (signing in) or its id's (a signed-in password change), the two
`UnlockUser` clears.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.identity.application.permissions import IdentityPermission
from app.modules.identity.application.sign_in_throttle import user_id_key, username_key
from app.modules.identity.domain.throttle import ThrottleKind
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from app.modules.identity.domain.throttle import ThrottleKey
    from app.modules.identity.domain.user import User
    from app.shared_kernel.actor import Actor

_ADDRESS_KINDS = frozenset({ThrottleKind.IP, ThrottleKind.TOKEN_IP})


def account_keys(user: User) -> tuple[ThrottleKey, ThrottleKey]:
    """The two counters that lock an account."""
    return username_key(user.username), user_id_key(user.id)


def account_lock(user: User, locked: Mapping[ThrottleKey, datetime]) -> datetime | None:
    """When the account's lock ends, the later of its two; None if it is not locked."""
    ends = [locked[key] for key in account_keys(user) if key in locked]
    return max(ends, default=None)


@dataclass(kw_only=True, frozen=True)
class LockGroup:
    """How many of one kind are locked, and when the first and last lock end."""

    count: int = 0
    first_ends_at: datetime | None = None
    last_ends_at: datetime | None = None

    @classmethod
    def of(cls, ends: Iterable[datetime]) -> LockGroup:
        """The group for these lock ends."""
        found = sorted(ends)
        if not found:
            return cls()
        return cls(count=len(found), first_ends_at=found[0], last_ends_at=found[-1])


@dataclass(kw_only=True, frozen=True)
class SignInLocks:
    """Every lock in force: accounts, and those that belong to no account."""

    accounts: LockGroup
    # Locked sign-in names that match no account, which is what guessing looks like.
    unknown_names: LockGroup
    # Client addresses, for signing in and for API tokens.
    addresses: LockGroup
    # Remembered browsers, each counted on its own, higher limit.
    browsers: LockGroup


def summarise_locks(
    locked: Mapping[ThrottleKey, datetime], users: Sequence[User]
) -> SignInLocks:
    """Sort what is locked into accounts and each kind that belongs to none."""
    known = {key for user in users for key in account_keys(user)}
    return SignInLocks(
        accounts=LockGroup.of(
            end for user in users if (end := account_lock(user, locked)) is not None
        ),
        unknown_names=LockGroup.of(
            end
            for key, end in locked.items()
            if key.kind is ThrottleKind.USERNAME and key not in known
        ),
        addresses=LockGroup.of(
            end for key, end in locked.items() if key.kind in _ADDRESS_KINDS
        ),
        browsers=LockGroup.of(
            end for key, end in locked.items() if key.kind is ThrottleKind.DEVICE
        ),
    )


async def read_locks(repos: IdentityRepos, now: datetime) -> SignInLocks:
    """Every lock in force at `now`; the accounts are read only when something is."""
    locked = await repos.attempts.all_locked(now=now)
    users = await repos.users.list_all() if locked else []
    return summarise_locks(locked, users)


@dataclass(kw_only=True, frozen=True)
class GetSignInLocksQuery:
    """Nothing to choose: the report covers every lock in force now."""


class GetSignInLocks(QueryHandler[IdentityRepos, GetSignInLocksQuery, SignInLocks]):
    """Report every sign-in lock in force, for the administrators' Users page."""

    access: ClassVar[Access] = Requires(IdentityPermission.LIST_USERS)

    async def _handle(self, request: GetSignInLocksQuery, actor: Actor) -> SignInLocks:
        """Count each kind of lock, with when the first and last end.

        Raises:
            ForbiddenError: If `actor` lacks `identity:user:list`.
        """
        return await read_locks(self._repos, datetime.now(UTC))
