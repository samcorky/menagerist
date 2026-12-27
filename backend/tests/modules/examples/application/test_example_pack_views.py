"""Saved views an example pack brings: made on install, gone or kept on removal."""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.examples.adapters.platform.in_memory_type_source_target import (
    InMemoryTypeSourceTarget,
)
from app.modules.examples.application.install_example_pack import (
    InstallExamplePack,
    InstallExamplePackCommand,
    InstallResult,
)
from app.modules.examples.application.uninstall_example_pack import (
    UninstallExamplePack,
    UninstallExamplePackCommand,
    UninstallResult,
)
from app.modules.examples.domain.errors import InstallFailedError
from app.modules.transfer.domain.bundle import BundleView
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import InvalidBundleError
from app.modules.transfer.domain.removal import KEEP_EDITED, KEEP_IN_USE
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from app.modules.examples.domain.pack import ExamplePack
    from app.modules.views.domain.view import View
    from tests.modules.examples.conftest import MakeWorld, SamplePack, World

SIGNINGS = BundleView(
    ref="signings",
    name="Signings",
    kind="timeline",
    setup={
        "type": "demo-record",
        "lanes": {
            "by": "related",
            "relationship": "demo-signed-by",
            "direction": "out",
            "layout": "bands",
            "order": "busiest",
            "shown": [],
        },
    },
)
AROUND_ADA = BundleView(
    ref="around-ada",
    name="Around Ada",
    kind="connections",
    setup={"steps": 2},
    start_ref="ada",
)


def _pack(sample_pack: SamplePack, *views: BundleView) -> ExamplePack:
    return replace(sample_pack(), views=views or (SIGNINGS, AROUND_ADA))


async def _install(world: World, *, views: bool = True) -> InstallResult:
    return await InstallExamplePack(
        world.uow,
        InMemoryAccessGuard(),
        world.catalogue,
        world.presets,
        world.graph,
        world.collections,
        world.covers,
        InMemoryTypeSourceTarget(),
        views=world.views if views else None,
    ).handle(InstallExamplePackCommand(pack_id="demo"), world.actor)


async def _uninstall(world: World) -> UninstallResult:
    return await UninstallExamplePack(
        world.uow,
        InMemoryAccessGuard(),
        world.catalogue,
        world.presets,
        world.graph,
        world.collections,
        world.covers,
        views=world.views,
    ).handle(UninstallExamplePackCommand(pack_id="demo"), world.actor)


async def _views(world: World) -> dict[str, View]:
    every = await world.view_repos.views.list_every(scope=ContentFilter.everyone())
    return {view.name: view for view in every}


async def _ada(world: World) -> str:
    nodes = await world.graph_repos.nodes.list(
        scope=ContentFilter.everyone(), after=None, limit=10
    )
    return next(str(node.id) for node in nodes if node.name == "Ada")


async def test_install_saves_the_views_set_up_as_a_request_would(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Defaults filled in, a link from the name, and a start the item made."""
    world = make_world(_pack(sample_pack))

    result = await _install(world)

    assert (result.created.views, result.adopted.views) == (2, 0)
    views = await _views(world)
    signings: dict[str, Any] = views["Signings"].setup
    assert views["Signings"].slug.value == "signings"
    assert views["Signings"].kind.value == "timeline"
    assert signings["lanes"] == {
        "by": "related",
        "type": None,
        "key": None,
        "relationship": "demo-signed-by",
        "direction": "out",
        "part": None,
        "layout": "bands",
        "order": "busiest",
        "shown": [],
        "most": 4,
        "rest": True,
        "none": True,
    }
    assert signings["oldest_first"] is False
    assert views["Around Ada"].setup["start"] == await _ada(world)
    assert views["Around Ada"].setup["steps"] == 2


async def test_uninstall_deletes_the_views_for_good(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Not to Recently deleted: the person never made them."""
    world = make_world(_pack(sample_pack))
    await _install(world)

    result = await _uninstall(world)

    assert result.removed.views == 2
    assert result.kept == ()
    assert await _views(world) == {}
    deleted = await world.view_repos.views.list_deleted(
        scope=ContentFilter.everyone(), page=PageRequest(limit=10)
    )
    assert deleted.items == []


async def test_a_view_the_person_changed_is_kept_and_taken_back(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """As a changed collection is; a reinstall does not make it twice."""
    world = make_world(_pack(sample_pack))
    await _install(world)
    signings = (await _views(world))["Signings"]
    signings.rename("My signings")
    await world.view_repos.views.save(signings)

    removed = await _uninstall(world)
    reinstalled = await _install(world)

    assert [(k.kind, k.label, k.reason) for k in removed.kept] == [
        (EntityKind.VIEW, "Signings", KEEP_EDITED)
    ]
    assert (reinstalled.created.views, reinstalled.adopted.views) == (1, 1)
    assert sorted(await _views(world)) == ["Around Ada", "My signings"]


async def test_a_kept_view_keeps_the_item_it_starts_from(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Else a reinstall would take it back starting from an item that is gone."""
    world = make_world(_pack(sample_pack, AROUND_ADA))
    await _install(world)
    ada = await _ada(world)
    around = (await _views(world))["Around Ada"]
    around.rename("Ada's circle")
    await world.view_repos.views.save(around)

    removed = await _uninstall(world)
    reinstalled = await _install(world)

    assert {(k.kind, k.label, k.reason) for k in removed.kept} == {
        (EntityKind.VIEW, "Around Ada", KEEP_EDITED),
        (EntityKind.ITEM, "Ada", KEEP_IN_USE),
        (EntityKind.ITEM_TYPE, "Person", KEEP_IN_USE),
    }
    assert (reinstalled.adopted.items, reinstalled.adopted.views) == (1, 1)
    assert await _ada(world) == ada
    assert (await _views(world))["Ada's circle"].setup["start"] == ada


async def test_a_setup_no_view_can_have_refuses_the_install(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """Saying where, and leaving nothing behind."""
    wrong = replace(SIGNINGS, setup={"oldest_first": "sometimes"})
    world = make_world(_pack(sample_pack, wrong))

    with pytest.raises((InstallFailedError, InvalidBundleError), match="oldest_first"):
        await _install(world)

    assert await _views(world) == {}


async def test_a_pack_with_views_needs_somewhere_to_save_them(
    make_world: MakeWorld, sample_pack: SamplePack
) -> None:
    """A run that cannot make views says so."""
    world = make_world(_pack(sample_pack))

    with pytest.raises(
        (InstallFailedError, InvalidBundleError), match="cannot make saved views"
    ):
        await _install(world, views=False)
