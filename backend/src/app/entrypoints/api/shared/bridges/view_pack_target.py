"""Saved views for example packs: the transfer pipeline's view target."""

import uuid  # noqa: TC003
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends
from pydantic import ValidationError

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.entrypoints.api.shared.bridges.view_filters import GraphFilterChecker
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.transfer.domain.errors import InvalidBundleError
from app.modules.transfer.ports.targets import Created, Inspection, RemoveResult
from app.modules.views.adapters.api.view.schemas import setup_to_store
from app.modules.views.adapters.persistence.unit_of_work import (
    build_views_repos,
    create_in_memory_views_uow,
    create_views_uow,
)
from app.modules.views.application.create_view import CreateView, CreateViewCommand
from app.modules.views.application.delete_view import DeleteView, DeleteViewCommand
from app.modules.views.application.purge_deleted_view import (
    PurgeDeletedView,
    PurgeDeletedViewCommand,
)
from app.modules.views.domain.view import ViewKind
from app.platform.database import get_session_factory
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from contextlib import AbstractAsyncContextManager

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.transfer.domain.bundle import BundleView
    from app.modules.views.ports.filter_checker import FilterChecker
    from app.modules.views.ports.unit_of_work import ViewsRepos, ViewsUnitOfWork
    from app.shared_kernel.access_guard import AccessGuard


class ViewPackTarget:
    """Implements `ViewTarget` with the views use cases, run as `actor`."""

    def __init__(
        self,
        *,
        uow: Callable[[], ViewsUnitOfWork],
        read: Callable[[], AbstractAsyncContextManager[ViewsRepos]],
        checker: Callable[[], AbstractAsyncContextManager[FilterChecker]],
        actor: Actor,
        access: AccessGuard | None = None,
    ) -> None:
        self._uow = uow
        self._read = read
        self._checker = checker
        self._actor = actor
        self._access = access or get_access_guard()
        self._scope = self._access.scope_for(actor)

    async def create_view(
        self, spec: BundleView, *, start: uuid.UUID | None
    ) -> Created:
        """Check the setup as a request's would be, save the view and return it.

        Raises:
            InvalidBundleError: If its setup is not one a view can have.
        """
        raw: dict[str, Any] = {**spec.setup, "kind": spec.kind}
        if start is not None:
            raw["start"] = str(start)
        try:
            setup = setup_to_store(raw)
        except ValidationError as exc:
            problem = exc.errors()[0]
            where = ".".join(str(part) for part in problem["loc"])
            raise InvalidBundleError(
                f"view '{spec.ref}' setup at '{where}': {problem['msg']}"
            ) from exc
        async with self._checker() as checker:
            view = await CreateView(self._uow(), self._access, checker).handle(
                CreateViewCommand(
                    name=spec.name, kind=ViewKind(spec.kind), setup=setup
                ),
                self._actor,
            )
        inspection = await self.inspect(view.id)
        if inspection is None:  # pragma: no cover - only if deleted concurrently
            raise RuntimeError(f"View {view.id} vanished after creation")
        return Created(entity_id=view.id, content=inspection.content)

    async def inspect(self, view_id: uuid.UUID) -> Inspection | None:
        """Return the view as it is now, or `None` if it is gone."""
        async with self._read() as repos:
            view = await repos.views.get(view_id, scope=self._scope)
        if view is None:
            return None
        return Inspection(
            content={"name": view.name, "kind": view.kind.value, "setup": view.setup}
        )

    async def remove(self, view_id: uuid.UUID) -> RemoveResult:
        """Delete a view the actor owns for good, not to Recently deleted.

        Run as the system, as a collection's purge is: a token may install packs
        but is never granted the purge permission.
        """
        if await self.inspect(view_id) is None:
            return RemoveResult.ALREADY_GONE
        await DeleteView(self._uow(), self._access).handle(
            DeleteViewCommand(view_id=view_id), SYSTEM_ACTOR
        )
        await PurgeDeletedView(self._uow(), self._access).handle(
            PurgeDeletedViewCommand(view_id=view_id), SYSTEM_ACTOR
        )
        return RemoveResult.REMOVED


def build_view_pack_target(
    session_factory: async_sessionmaker[AsyncSession], actor: Actor
) -> ViewPackTarget:
    """The view target over Postgres sessions, acting as `actor`."""

    @asynccontextmanager
    async def read() -> AsyncIterator[ViewsRepos]:
        async with session_factory() as session:
            yield build_views_repos(session)

    @asynccontextmanager
    async def checker() -> AsyncIterator[FilterChecker]:
        # The same checker as `POST /views` uses.
        async with session_factory() as session:
            yield GraphFilterChecker(build_search_graph_repos(session))

    return ViewPackTarget(
        uow=lambda: create_views_uow(session_factory),
        read=read,
        checker=checker,
        actor=actor,
    )


def in_memory_view_pack_target(
    repos: ViewsRepos, checker: FilterChecker, actor: Actor
) -> ViewPackTarget:
    """The view target over in-memory repositories, for tests."""

    @asynccontextmanager
    async def read() -> AsyncIterator[ViewsRepos]:
        yield repos

    @asynccontextmanager
    async def checking() -> AsyncIterator[FilterChecker]:
        yield checker

    return ViewPackTarget(
        uow=lambda: create_in_memory_views_uow(repos),
        read=read,
        checker=checking,
        actor=actor,
    )


def get_view_pack_target(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ViewPackTarget:
    """Return the view target over Postgres, acting as the signed-in person."""
    return build_view_pack_target(session_factory, actor)
