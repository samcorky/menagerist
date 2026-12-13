import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.area import AreaNotFoundError
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class DeleteAreaCommand:
    """Which area."""

    area_id: uuid.UUID


class DeleteArea(CommandHandler[GraphUnitOfWork, DeleteAreaCommand, None]):
    """Forget a saved area. A search that named it then matches nothing."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    async def _handle(self, command: DeleteAreaCommand, actor: Actor) -> None:
        """Delete the area or raise AreaNotFoundError."""
        async with self._uow as repos:
            assert repos.areas is not None  # both builders supply one
            area = await repos.areas.get(command.area_id, scope=self.scope(actor))
            if area is None:
                msg = f"Area {command.area_id} not found"
                raise AreaNotFoundError(msg)
            await repos.areas.delete(area.id)
            await self._uow.commit()
