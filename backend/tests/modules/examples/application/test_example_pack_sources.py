"""A pack names the sources its item types are filled in from."""

import json
import uuid
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

from app.entrypoints.api.shared.bridges.example_type_sources import TypeSourcePackTarget
from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_provider_registry,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.examples.adapters.platform import file_pack_catalogue
from app.modules.examples.adapters.platform.in_memory_type_source_target import (
    InMemoryTypeSourceTarget,
)
from app.modules.examples.adapters.platform.pack_parser import parse_pack
from app.modules.examples.application.install_example_pack import (
    InstallExamplePack,
    InstallExamplePackCommand,
)
from app.modules.examples.domain.pack import PackSource
from app.modules.graph.application.field_definitions import field_kind
from app.modules.transfer.domain.errors import InvalidBundleError
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

PACKS = Path(file_pack_catalogue.__file__).parents[2] / "packs"
WITH_SOURCES = ["film-formats", "movies", "music", "music-formats"]

if TYPE_CHECKING:
    from tests.modules.examples.conftest import MakeWorld

TYPE_ID = uuid.UUID(int=7)
FILMS = PackSource(type_ref="film", provider="tmdb", kind="movie")


def _data(*sources: dict[str, object]) -> dict[str, object]:
    return {
        "format": "menagerist-example-pack",
        "version": 10,
        "id": "demo",
        "item_types": [{"ref": "film", "slug": "film", "label": "Film"}],
        "sources": list(sources),
    }


def _target(
    *, existing: list[object] | None = None
) -> tuple[TypeSourcePackTarget, AsyncMock]:
    current, replace = AsyncMock(), AsyncMock()
    current.handle.return_value = existing or []
    registry = get_provider_registry()
    return TypeSourcePackTarget(current, replace, registry), replace.handle


@pytest.mark.parametrize(
    ("sources", "message"),
    [
        ([{"type": "book", "provider": "tmdb", "kind": "movie"}], "unknown item type"),
        ([{"type": "film", "provider": "tmdb", "kind": "movie"}] * 2, "twice"),
    ],
)
def test_a_bad_source_is_rejected(
    sources: list[dict[str, object]], message: str
) -> None:
    """A source names one of the pack's own types, once for each provider."""
    with pytest.raises(InvalidBundleError, match=message):
        parse_pack(_data(*sources))


async def test_installing_gives_each_new_type_its_sources(
    make_world: MakeWorld,
) -> None:
    """Only the types the pack creates are given sources."""
    pack = parse_pack(json.loads((PACKS / "movies.json").read_text("utf-8")))
    world = make_world(pack)
    target = InMemoryTypeSourceTarget()

    await InstallExamplePack(
        world.uow,
        InMemoryAccessGuard(),
        world.catalogue,
        world.presets,
        world.graph,
        world.collections,
        world.covers,
        target,
        views=world.views,
    ).handle(InstallExamplePackCommand(pack_id=pack.id), world.actor)

    given = sorted(s.type_ref for held in target.sources.values() for s in held)
    assert given == ["film", "person"]


async def test_a_type_is_given_the_sources_this_server_has() -> None:
    """A source it does not have is left out, and the rest are kept."""
    target, replaced = _target()
    unknown = [
        PackSource(type_ref="film", provider="nowhere", kind="movie"),
        PackSource(type_ref="film", provider="tvmaze", kind="opera"),
    ]

    await target.add(TYPE_ID, [FILMS, *unknown], SYSTEM_ACTOR)

    command = replaced.await_args_list[0].args[0]
    assert [c.provider for c in command.sources] == ["tmdb"]


async def test_nothing_is_written_when_no_source_is_known() -> None:
    """There is nothing to give."""
    target, replaced = _target()

    await target.add(
        TYPE_ID,
        [PackSource(type_ref="film", provider="nowhere", kind="movie")],
        SYSTEM_ACTOR,
    )

    replaced.assert_not_awaited()


async def test_a_type_that_has_sources_keeps_its_own() -> None:
    """What a person chose is not replaced."""
    target, replaced = _target(existing=[object()])

    await target.add(TYPE_ID, [FILMS], SYSTEM_ACTOR)

    replaced.assert_not_awaited()


async def test_a_source_that_cannot_be_set_does_not_fail_the_install() -> None:
    """The pack is installed by then, and works without it."""
    target, replaced = _target()
    replaced.side_effect = InvalidBundleError("no such field")

    await target.add(TYPE_ID, [FILMS], SYSTEM_ACTOR)

    replaced.assert_awaited_once()


@pytest.mark.parametrize("pack_id", WITH_SOURCES)
def test_a_shipped_packs_sources_exist_and_map_to_its_fields(pack_id: str) -> None:
    """A source or field that is not there, or cannot be written, does nothing."""
    pack = parse_pack(json.loads((PACKS / f"{pack_id}.json").read_text("utf-8")))
    registry = get_provider_registry()
    schemas = {t.ref: t.attributes_schema for t in pack.item_types}

    assert pack.sources
    for source in pack.sources:
        assert registry.get(source.provider).info.kind(source.kind) is not None
        schema = schemas[source.type_ref] or {}
        writable = {"name", "description", "tags"} | {
            key
            for key, prop in schema.get("properties", {}).items()
            if field_kind(prop) in set(TargetKind)
        }
        assert set(source.mapping.values()) <= writable
