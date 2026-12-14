import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.area import Area, AreaNotFoundError
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class RenameAreaCommand:
    """Which area, and what to call it, if that is to change."""

    area_id: uuid.UUID
    name: str | None


class RenameArea(CommandHandler[GraphUnitOfWork, RenameAreaCommand, Area]):
    """Call a saved area something else. Searches name it by id, so they keep it."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    async def _handle(self, command: RenameAreaCommand, actor: Actor) -> Area:
        """Return the renamed area.

        Raises:
            AreaNotFoundError: If the caller has no such area.
            InvalidAreaError: If the name will not do.
        """
        async with self._uow as repos:
            assert repos.areas is not None  # both builders supply one
            area = await repos.areas.get(command.area_id, scope=self.scope(actor))
            if area is None:
                msg = f"Area {command.area_id} not found"
                raise AreaNotFoundError(msg)
            if command.name is not None:
                area.rename(command.name)
                await repos.areas.save(area)
                await self._uow.commit()
        return area
