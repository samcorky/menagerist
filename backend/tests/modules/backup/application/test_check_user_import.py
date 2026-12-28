"""Whether an account can take a personal import."""

from uuid import uuid7

from app.modules.backup.adapters.persistence.in_memory_user_database_restorer import (
    InMemoryUserDatabaseRestorer,
)
from app.modules.backup.application.check_user_import import (
    CheckUserImport,
    CheckUserImportQuery,
)
from app.modules.backup.application.permissions import BackupPermission
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor


def test_checking_is_read_with_the_import_permission() -> None:
    """Whoever may import may ask whether they can."""
    assert CheckUserImport.access == Content(BackupPermission.IMPORT_OWN_DATA)


async def test_only_an_account_with_nothing_of_its_own_can_import() -> None:
    """Someone else's content does not count against the caller."""
    alice, bob = Actor(id=uuid7()), Actor(id=uuid7())
    restorer = InMemoryUserDatabaseRestorer(
        "revision",
        tables={"node_types": [{"id": str(uuid7()), "owner_id": str(alice.id)}]},
    )
    check = CheckUserImport(restorer, InMemoryAccessGuard())

    assert (await check.handle(CheckUserImportQuery(), alice)).possible is False
    assert (await check.handle(CheckUserImportQuery(), bob)).possible is True
