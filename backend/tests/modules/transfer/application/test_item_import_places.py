"""Importing places: a latitude and longitude column pair, or one holding both."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
    InMemoryItemImportRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_source_link_repository import (
    InMemorySourceLinkRepository,
)
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.application.item_import import (
    ImportItems,
    ItemImportRequest,
    PlanItemImport,
)
from app.modules.transfer.domain.bundle import BundleItemType
from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.tabular import ColumnMapping
from app.modules.transfer.ports.unit_of_work import TransferRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from tests.modules.conftest import Shared, Targets

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "found": {
            "title": "Found at",
            "type": "object",
            "properties": {
                "lat": {"type": "number", "minimum": -90, "maximum": 90},
                "lon": {"type": "number", "minimum": -180, "maximum": 180},
            },
            "required": ["lat", "lon"],
            "x-menagerist": {"kind": "location"},
        },
    },
}
PAIR = (
    ColumnMapping(column="name", target="name"),
    ColumnMapping(column="latitude", target="found.lat"),
    ColumnMapping(column="longitude", target="found.lon"),
)
ONE = (
    ColumnMapping(column="name", target="name"),
    ColumnMapping(column="where", target="found"),
)


def _repos() -> TransferRepos:
    return TransferRepos(
        links=InMemorySourceLinkRepository(), imports=InMemoryItemImportRepository()
    )


async def _with_type(shared: Shared) -> Targets:
    t = shared.targets(ALICE)
    await t.graph.create_item_type(
        BundleItemType(ref="coin", slug="coin", label="Coin", attributes_schema=SCHEMA),
        {},
    )
    return t


def _request(
    header: str, body: str, mapping: tuple[ColumnMapping, ...]
) -> ItemImportRequest:
    return ItemImportRequest(
        data=f"{header}\n{body}".encode(), item_type="coin", mapping=mapping
    )


async def _found(shared: Shared) -> dict[str, object]:
    nodes = await shared.graph_repos.nodes.list(
        after=None, limit=100, scope=ContentFilter.everyone()
    )
    return {n.name: n.attributes.get("found") for n in nodes}


async def test_two_columns_make_one_place(shared: Shared) -> None:
    """Latitude and longitude become the field's point; a blank pair leaves it out."""
    t = await _with_type(shared)
    request = _request(
        "name,latitude,longitude", "Penny,51.5074,-0.1278\nFarthing,,\n", PAIR
    )

    await ImportItems(
        create_in_memory_transfer_uow(_repos()),
        InMemoryAccessGuard(),
        t.presets,
        t.graph,
    ).handle(request, ALICE)

    assert await _found(shared) == {
        "Penny": {"lat": 51.5074, "lon": -0.1278},
        "Farthing": None,
    }


@pytest.mark.parametrize(
    "text", ["51.5074, -0.1278", "51.5074;-0.1278", "51.5074 -0.1278"]
)
async def test_one_column_holds_both(shared: Shared, text: str) -> None:
    """The pair may be split by a comma, a semicolon or a space."""
    t = await _with_type(shared)
    request = _request("name,where", f'Penny,"{text}"\n', ONE)

    await ImportItems(
        create_in_memory_transfer_uow(_repos()),
        InMemoryAccessGuard(),
        t.presets,
        t.graph,
    ).handle(request, ALICE)

    assert await _found(shared) == {"Penny": {"lat": 51.5074, "lon": -0.1278}}


@pytest.mark.parametrize(
    ("lat", "lon", "message"),
    [
        ("-122.4", "37.7", "are latitude and longitude the wrong way round"),
        ("95", "200", "latitude 95 is outside -90 to 90"),
        ("10", "200", "longitude 200 is outside -180 to 180"),
        ("north", "1", "'north' is not a latitude"),
        ("nan", "1", "'nan' is not a latitude"),
        ("1", "inf", "'inf' is not a longitude"),
        ("10", "", "longitude is empty; a place needs both"),
        ("", "10", "latitude is empty; a place needs both"),
    ],
)
async def test_a_bad_pair_names_the_row_and_field(
    shared: Shared, lat: str, lon: str, message: str
) -> None:
    """Out of range, swapped, not a number or half missing: reported, not guessed."""
    t = await _with_type(shared)
    request = _request("name,latitude,longitude", f"Penny,{lat},{lon}\n", PAIR)

    plan = await PlanItemImport(
        _repos(), InMemoryAccessGuard(), t.presets, t.graph
    ).handle(request, ALICE)

    assert not plan.ready
    assert plan.blockers[0].reason.startswith("Row 2, Found at: ")
    assert message in plan.blockers[0].reason


async def test_one_column_that_is_not_a_place_is_refused(shared: Shared) -> None:
    """Text that is not two numbers says so."""
    t = await _with_type(shared)
    request = _request("name,where", "Penny,London\n", ONE)

    plan = await PlanItemImport(
        _repos(), InMemoryAccessGuard(), t.presets, t.graph
    ).handle(request, ALICE)

    assert "'London' is not a place" in plan.blockers[0].reason


@pytest.mark.parametrize(
    "mapping",
    [
        (
            ColumnMapping(column="name", target="name"),
            ColumnMapping(column="latitude", target="found.lat"),
        ),
        (*PAIR, ColumnMapping(column="where", target="found")),
        (
            ColumnMapping(column="name", target="name"),
            ColumnMapping(column="latitude", target="name.lat"),
        ),
    ],
)
async def test_a_half_a_place_or_a_double_mapping_is_refused(
    shared: Shared, mapping: tuple[ColumnMapping, ...]
) -> None:
    """The mapping must give a field a whole place, once, on a location field."""
    t = await _with_type(shared)
    request = _request("name,latitude,longitude,where", "Penny,1,2,3 4\n", mapping)

    with pytest.raises(InvalidImportFileError):
        await PlanItemImport(
            _repos(), InMemoryAccessGuard(), t.presets, t.graph
        ).handle(request, ALICE)
