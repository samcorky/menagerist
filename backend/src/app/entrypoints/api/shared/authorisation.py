from typing import TYPE_CHECKING

from app.entrypoints.api.shared.permissions import ALL_PERMISSIONS, Permission, expand
from app.modules.backup.application.permissions import BackupPermission
from app.modules.catalogue.application.permissions import CataloguePermission
from app.modules.collections.application.permissions import CollectionPermission
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.examples.application.permissions import ExamplePermission
from app.modules.graph.application.permissions import GraphPermission
from app.modules.identity.application.permissions import IdentityPermission
from app.modules.media.application.permissions import MediaPermission
from app.modules.presets.application.permissions import PresetPermission
from app.modules.system.application.permissions import SystemPermission
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.views.application.permissions import ViewPermission
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.authorisation import AuthorisationPort

# Permissions for owned content and the shared catalogue.
CONTENT_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        GraphPermission.ITEM_READ,
        GraphPermission.ITEM_WRITE,
        GraphPermission.ITEM_PURGE,
        GraphPermission.TYPE_READ,
        GraphPermission.TYPE_WRITE,
        GraphPermission.DELETE_NODE_TYPE,
        GraphPermission.DELETE_EDGE_TYPE,
        GraphPermission.PURGE_NODE_TYPE_ATTRIBUTE,
        GraphPermission.PURGE_EDGE_TYPE_ATTRIBUTE,
        MediaPermission.ITEM_READ,
        MediaPermission.ITEM_WRITE,
        CollectionPermission.COLLECTION_READ,
        CollectionPermission.COLLECTION_WRITE,
        CollectionPermission.COLLECTION_PURGE,
        ViewPermission.VIEW_READ,
        ViewPermission.VIEW_WRITE,
        ViewPermission.VIEW_PURGE,
        PresetPermission.PRESET_READ,
        PresetPermission.PRESET_WRITE,
        ExamplePermission.PACK_READ,
        ExamplePermission.PACK_INSTALL,
        CataloguePermission.ENTRY_READ,
        CataloguePermission.ENTRY_INSTALL,
        EnrichmentPermission.PROVIDER_READ,
        EnrichmentPermission.SOURCE_READ,
        EnrichmentPermission.SOURCE_WRITE,
        TransferPermission.BUNDLE_READ,
        TransferPermission.BUNDLE_IMPORT,
        BackupPermission.EXPORT_OWN_DATA,
        BackupPermission.IMPORT_OWN_DATA,
    }
)

# Granted to every signed-in member: their content, and seeing who people are.
MEMBER_PERMISSIONS: frozenset[Permission] = CONTENT_PERMISSIONS | {
    IdentityPermission.VIEW_PICTURES,
}

# Held by administrators only, yet a token may carry it: a monitoring system scrapes
# with a bearer token, as it cannot sign in. A token's owner must still hold it, so a
# member is never able to grant it.
TOKEN_ONLY_ADMIN_PERMISSIONS: frozenset[Permission] = frozenset(
    {SystemPermission.READ_METRICS}
)

# What a token may be granted: the content permissions minus the backup ones, the
# irreversible purges and the type deletions, which stay with a signed-in person.
TOKEN_GRANTABLE_PERMISSIONS: frozenset[Permission] = (
    MEMBER_PERMISSIONS
    - {
        IdentityPermission.VIEW_PICTURES,
        GraphPermission.ITEM_PURGE,
        GraphPermission.DELETE_NODE_TYPE,
        GraphPermission.DELETE_EDGE_TYPE,
        GraphPermission.PURGE_NODE_TYPE_ATTRIBUTE,
        GraphPermission.PURGE_EDGE_TYPE_ATTRIBUTE,
        CollectionPermission.COLLECTION_PURGE,
        ViewPermission.VIEW_PURGE,
        BackupPermission.EXPORT_OWN_DATA,
        BackupPermission.IMPORT_OWN_DATA,
    }
) | TOKEN_ONLY_ADMIN_PERMISSIONS

# Derived: what only administrators hold.
ADMIN_ONLY_ACTIONS: frozenset[Permission] = ALL_PERMISSIONS - MEMBER_PERMISSIONS


class RoleAuthorisationAdapter:
    """Role-based `AuthorisationPort` over an actor's effective permissions.

    The system actor and administrators hold every permission; members hold
    `MEMBER_PERMISSIONS`. Grants expand through the implication catalogue, and a
    permission outside the catalogue is denied to everyone. A token actor's grants
    cap what its owner holds; grant strings outside the catalogue deny.
    """

    def __init__(
        self,
        member_permissions: frozenset[Permission] = MEMBER_PERMISSIONS,
    ) -> None:
        self._member_permissions = member_permissions

    def effective_permissions(self, actor: Actor) -> frozenset[Permission]:
        """Return every permission `actor` holds, implications included."""
        granted = (
            ALL_PERMISSIONS
            if actor.is_admin or actor.is_system
            else self._member_permissions
        )
        held = expand(granted)
        if actor.grants is None:
            return held
        ceiling = expand(p for p in ALL_PERMISSIONS if p.value in actor.grants)
        return held & ceiling

    async def check(self, actor: Actor, action: str) -> None:
        """Raise `ForbiddenError` unless `action` is in the actor's permissions."""
        if action not in self.effective_permissions(actor):
            raise ForbiddenError("You do not have permission to do that.")


_authorisation_port = RoleAuthorisationAdapter()


def get_role_authorisation() -> RoleAuthorisationAdapter:
    """Return the process-wide role-based authorisation adapter."""
    return _authorisation_port


def get_authorisation_port() -> AuthorisationPort:
    """Return the process-wide `AuthorisationPort` adapter."""
    return _authorisation_port
