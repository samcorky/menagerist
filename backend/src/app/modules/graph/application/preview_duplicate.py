import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.retype_copy import (
    LeftBehind,
    fields_it_has_now,
    fields_of_type,
    split_values,
    target_type,
)
from app.modules.graph.domain.errors import NodeNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class PreviewDuplicateQuery:
    """Request to look at a copy of an item made as `type`; none means untyped."""

    node_id: uuid.UUID
    type: str | None = field(default=None)


@dataclass(frozen=True, kw_only=True)
class DuplicatePreview:
    """The values that copy would not take with it."""

    left_behind: tuple[LeftBehind, ...]


class PreviewDuplicate(
    QueryHandler[GraphRepos, PreviewDuplicateQuery, DuplicatePreview]
):
    """Say what a copy made as another type would leave behind."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(repos, guard)
        self._choice_lists = choice_lists

    async def _handle(
        self, query: PreviewDuplicateQuery, actor: Actor
    ) -> DuplicatePreview:
        """Compare the item's values with the fields of the chosen type."""
        source = await self._repos.nodes.get(query.node_id, scope=self.scope(actor))
        if source is None:
            raise NodeNotFoundError(f"Node {query.node_id} not found")
        self._guard.assert_can_view(actor, source.owner_id)
        slug = target_type(source, query.type, clear=query.type is None)
        if slug == source.type:
            return DuplicatePreview(left_behind=())
        new_schema = await fields_of_type(self._repos, slug, scope=self.scope(actor))
        _, left = await split_values(
            source,
            await fields_it_has_now(self._repos, source),
            new_schema,
            choice_lists=self._choice_lists,
        )
        return DuplicatePreview(left_behind=left)
