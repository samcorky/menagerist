from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.domain.app_info import AppInfo
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.system.ports.app_info_port import AppInfoPort
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetAboutQuery:
    """Request for what the About page shows."""


class GetAbout(UseCase[GetAboutQuery, AppInfo]):
    """Report the name, version and where the source lives, to a signed-in person.

    The name and version are public. Where the source lives comes from the build, so
    it is kept to people who are signed in, with the rest of what an instance says
    about how it was built.
    """

    access: ClassVar[Access] = OwnAccount()

    def __init__(self, app_info: AppInfoPort, guard: AccessGuard) -> None:
        self._app_info = app_info
        self._guard = guard

    async def _handle(self, query: GetAboutQuery, actor: Actor) -> AppInfo:
        """Return the application's version and build metadata."""
        return await self._app_info.load()
