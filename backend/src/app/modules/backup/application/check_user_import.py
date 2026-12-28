"""Whether the caller's account can take a personal import."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.backup.application.permissions import BackupPermission
from app.modules.backup.ports.user_database_restorer import UserDatabaseRestorer
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class CheckUserImportQuery:
    """Ask whether an import into the caller's account would be accepted."""


@dataclass(frozen=True, kw_only=True)
class UserImportCheck:
    """`possible` is false once the account holds anything of its own."""

    possible: bool


class CheckUserImport(
    QueryHandler[UserDatabaseRestorer, CheckUserImportQuery, UserImportCheck]
):
    """Apply the import's own emptiness rule without importing anything."""

    access: ClassVar[Access] = Content(BackupPermission.IMPORT_OWN_DATA)

    async def _handle(
        self, request: CheckUserImportQuery, actor: Actor
    ) -> UserImportCheck:
        """Report whether the caller's account is empty enough to import into."""
        self._guard.assert_can_view(actor, actor.id)
        return UserImportCheck(possible=not await self._repos.has_content(actor.id))
