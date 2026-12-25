from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.authorisation import (
    TOKEN_GRANTABLE_PERMISSIONS,
    RoleAuthorisationAdapter,
)
from app.modules.identity.application.list_grantable_permissions import (
    ListGrantablePermissions,
    ListGrantablePermissionsQuery,
)
from app.modules.identity.domain.user import Role
from app.modules.identity.ports.unit_of_work import IdentityRepos

if TYPE_CHECKING:
    from tests.modules.identity.application.conftest import ActorFor, Cases
    from tests.modules.identity.conftest import MakeUser, World

EXPECTED = sorted(p.value for p in TOKEN_GRANTABLE_PERMISSIONS)


async def test_a_member_sees_the_nineteen_grantable_content_permissions(
    cases: Cases, make_user: MakeUser, actor_for: ActorFor
) -> None:
    """Backup export and import are not offered, nor the administrators' metrics."""
    listed = await cases.list_grantable.handle(
        ListGrantablePermissionsQuery(), actor_for(make_user())
    )

    assert listed == [p for p in EXPECTED if p != "system:metrics:read"]
    assert len(listed) == 19
    assert not any(p.startswith("backup:") for p in listed)


async def test_an_admin_also_sees_the_metrics_permission(
    cases: Cases, make_user: MakeUser, actor_for: ActorFor
) -> None:
    """Reading metrics is the one administrator permission a token may carry."""
    listed = await cases.list_grantable.handle(
        ListGrantablePermissionsQuery(), actor_for(make_user(role=Role.ADMIN))
    )

    assert listed == EXPECTED
    assert "system:metrics:read" in listed
    assert len(listed) == 20


async def test_a_permission_the_role_lost_disappears(
    world: World, make_user: MakeUser, actor_for: ActorFor
) -> None:
    """The list reflects what the owner holds now."""
    reduced = frozenset(
        p for p in TOKEN_GRANTABLE_PERMISSIONS if p.value != "graph:type:write"
    )
    handler = ListGrantablePermissions(
        IdentityRepos(
            users=world.users,
            sessions=world.sessions,
            attempts=world.attempts,
            tokens=world.tokens,
            devices=world.devices,
        ),
        get_access_guard(),
        RoleAuthorisationAdapter(member_permissions=reduced),
        grantable=frozenset(EXPECTED),
    )

    listed = await handler.handle(
        ListGrantablePermissionsQuery(), actor_for(make_user())
    )

    assert "graph:type:write" not in listed
    assert "graph:item:read" in listed
