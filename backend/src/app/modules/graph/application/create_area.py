from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.area import MAX_AREAS, Area, AreaLimitError
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.outline import Outline

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class CreateAreaCommand:
    """A name and the outline to keep under it."""

    name: str
    outline: Outline


class CreateArea(CommandHandler[GraphUnitOfWork, CreateAreaCommand, Area]):
    """Keep an area to search inside, as the caller's own."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    async def _handle(self, command: CreateAreaCommand, actor: Actor) -> Area:
        """Return the new area.

        Raises:
            InvalidAreaError: If the name or outline will not do.
            AreaLimitError: If the caller keeps as many as they may.
        """
        area = Area.create(
            owner_id=actor.id, name=command.name, outline=command.outline
        )
        async with self._uow as repos:
            assert repos.areas is not None  # both builders supply one
            if len(await repos.areas.list(scope=self.scope(actor))) >= MAX_AREAS:
                msg = f"You can keep up to {MAX_AREAS} areas. Delete one first."
                raise AreaLimitError(msg)
            await repos.areas.add(area)
            await self._uow.commit()
        return area
