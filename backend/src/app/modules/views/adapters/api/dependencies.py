from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.view_filters import (
    GraphFilterChecker,
    get_filter_checker,
)
from app.modules.views.adapters.persistence.unit_of_work import (
    build_views_repos,
    create_views_uow,
)
from app.modules.views.application.create_view import CreateView
from app.modules.views.application.delete_view import DeleteView
from app.modules.views.application.get_view import GetView
from app.modules.views.application.list_deleted_views import ListDeletedViews
from app.modules.views.application.list_views import ListViews
from app.modules.views.application.purge_deleted_view import PurgeDeletedView
from app.modules.views.application.restore_view import RestoreView
from app.modules.views.application.update_view import UpdateView
from app.modules.views.ports.unit_of_work import ViewsRepos, ViewsUnitOfWork
from app.platform.database import get_session_factory
from app.shared_kernel.access_guard import AccessGuard

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def get_views_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> ViewsUnitOfWork:
    """Return a unit of work over the saved views, for commands."""
    return create_views_uow(session_factory)


async def get_views_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[ViewsRepos]:
    """Return a read-only repository bundle over the saved views."""
    async with session_factory() as session:
        yield build_views_repos(session)


def get_create_view_use_case(
    uow: Annotated[ViewsUnitOfWork, Depends(get_views_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    checker: Annotated[GraphFilterChecker, Depends(get_filter_checker)],
) -> CreateView:
    return CreateView(uow, guard, checker)


def get_update_view_use_case(
    uow: Annotated[ViewsUnitOfWork, Depends(get_views_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    checker: Annotated[GraphFilterChecker, Depends(get_filter_checker)],
) -> UpdateView:
    return UpdateView(uow, guard, checker)


def get_delete_view_use_case(
    uow: Annotated[ViewsUnitOfWork, Depends(get_views_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> DeleteView:
    return DeleteView(uow, guard)


def get_restore_view_use_case(
    uow: Annotated[ViewsUnitOfWork, Depends(get_views_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RestoreView:
    return RestoreView(uow, guard)


def get_purge_deleted_view_use_case(
    uow: Annotated[ViewsUnitOfWork, Depends(get_views_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> PurgeDeletedView:
    return PurgeDeletedView(uow, guard)


def get_get_view_use_case(
    repos: Annotated[ViewsRepos, Depends(get_views_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    checker: Annotated[GraphFilterChecker, Depends(get_filter_checker)],
) -> GetView:
    return GetView(repos, guard, checker)


def get_list_views_use_case(
    repos: Annotated[ViewsRepos, Depends(get_views_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListViews:
    return ListViews(repos, guard)


def get_list_deleted_views_use_case(
    repos: Annotated[ViewsRepos, Depends(get_views_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListDeletedViews:
    return ListDeletedViews(repos, guard)
