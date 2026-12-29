from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.identity.application.api_token_issue import held_grants
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.authorisation import AuthorisationPort


@dataclass(kw_only=True, frozen=True)
class ListGrantablePermissionsQuery:
    """Request for what a new token could be given."""


@dataclass(kw_only=True, frozen=True)
class TokenChoices:
    """The permissions and lifetimes a new token of the acting user may have."""

    permissions: list[str]
    default_days: int
    max_days: int
    never_allowed: bool


class ListGrantablePermissions(
    QueryHandler[IdentityRepos, ListGrantablePermissionsQuery, TokenChoices]
):
    """List the grantable permissions the acting user holds, and the lifetimes."""

    access: ClassVar[Access] = OwnAccount()

    def __init__(
        self,
        repos: IdentityRepos,
        guard: AccessGuard,
        authorisation: AuthorisationPort,
        *,
        grantable: frozenset[str],
        default_days: int,
        max_days: int,
        never_allowed: bool = False,
    ) -> None:
        super().__init__(repos, guard)
        self._authorisation = authorisation
        self._grantable = grantable
        self._default_days = default_days
        self._max_days = max_days
        self._never_allowed = never_allowed

    async def _handle(
        self, query: ListGrantablePermissionsQuery, actor: Actor
    ) -> TokenChoices:
        """Return the grantable permissions `actor` holds now, sorted, and lifetimes."""
        held = await held_grants(self._authorisation, actor, self._grantable)
        return TokenChoices(
            permissions=sorted(held),
            default_days=self._default_days,
            max_days=self._max_days,
            never_allowed=self._never_allowed,
        )
