from functools import lru_cache
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.example_targets import (
    CoverPackTarget,
    get_cover_pack_target,
)
from app.entrypoints.api.shared.bridges.example_type_sources import (
    TypeSourcePackTarget,
    get_type_source_pack_target,
)
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    PresetPackTarget,
    get_collection_pack_target,
    get_graph_pack_target,
    get_preset_pack_target,
)
from app.entrypoints.api.shared.bridges.view_pack_target import (
    ViewPackTarget,
    get_view_pack_target,
)
from app.modules.examples.adapters.persistence.unit_of_work import (
    build_example_repos,
    create_example_uow,
)
from app.modules.examples.adapters.platform.file_pack_catalogue import FilePackCatalogue
from app.modules.examples.application.install_example_pack import InstallExamplePack
from app.modules.examples.application.list_example_entities import ListExampleEntities
from app.modules.examples.application.list_example_packs import ListExamplePacks
from app.modules.examples.application.plan_example_pack_install import (
    PlanExamplePackInstall,
)
from app.modules.examples.application.uninstall_example_pack import UninstallExamplePack
from app.modules.examples.ports.pack_catalogue import PackCatalogue
from app.modules.examples.ports.unit_of_work import ExampleRepos, ExampleUnitOfWork
from app.platform.database import get_session_factory
from app.shared_kernel.access_guard import AccessGuard

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def get_example_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> ExampleUnitOfWork:
    """Return a unit of work over the installations table, for commands."""
    return create_example_uow(session_factory)


async def get_example_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[ExampleRepos]:
    """Return a read-only repository bundle, for queries."""
    async with session_factory() as session:
        yield build_example_repos(session)


@lru_cache(maxsize=1)
def _catalogue() -> FilePackCatalogue:
    return FilePackCatalogue()


def get_pack_catalogue() -> PackCatalogue:
    """Return the shipped-pack catalogue (parsed once per process)."""
    return _catalogue()


def get_list_example_packs_use_case(
    repos: Annotated[ExampleRepos, Depends(get_example_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[PackCatalogue, Depends(get_pack_catalogue)],
) -> ListExamplePacks:
    return ListExamplePacks(repos, guard, catalogue)


def get_list_example_entities_use_case(
    repos: Annotated[ExampleRepos, Depends(get_example_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListExampleEntities:
    return ListExampleEntities(repos, guard)


def get_plan_example_pack_install_use_case(
    repos: Annotated[ExampleRepos, Depends(get_example_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[PackCatalogue, Depends(get_pack_catalogue)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
    covers: Annotated[CoverPackTarget, Depends(get_cover_pack_target)],
    views: Annotated[ViewPackTarget, Depends(get_view_pack_target)],
) -> PlanExamplePackInstall:
    return PlanExamplePackInstall(
        repos, guard, catalogue, presets, graph, collections, covers, views=views
    )


def get_install_example_pack_use_case(
    uow: Annotated[ExampleUnitOfWork, Depends(get_example_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[PackCatalogue, Depends(get_pack_catalogue)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
    covers: Annotated[CoverPackTarget, Depends(get_cover_pack_target)],
    type_sources: Annotated[TypeSourcePackTarget, Depends(get_type_source_pack_target)],
    views: Annotated[ViewPackTarget, Depends(get_view_pack_target)],
) -> InstallExamplePack:
    return InstallExamplePack(
        uow,
        guard,
        catalogue,
        presets,
        graph,
        collections,
        covers,
        type_sources,
        views=views,
    )


def get_uninstall_example_pack_use_case(
    uow: Annotated[ExampleUnitOfWork, Depends(get_example_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    catalogue: Annotated[PackCatalogue, Depends(get_pack_catalogue)],
    presets: Annotated[PresetPackTarget, Depends(get_preset_pack_target)],
    graph: Annotated[GraphPackTarget, Depends(get_graph_pack_target)],
    collections: Annotated[CollectionPackTarget, Depends(get_collection_pack_target)],
    covers: Annotated[CoverPackTarget, Depends(get_cover_pack_target)],
    views: Annotated[ViewPackTarget, Depends(get_view_pack_target)],
) -> UninstallExamplePack:
    return UninstallExamplePack(
        uow, guard, catalogue, presets, graph, collections, covers, views=views
    )
