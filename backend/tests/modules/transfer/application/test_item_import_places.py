"""Importing places: a latitude and longitude column pair, or one holding both."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
    InMemoryItemImportRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_mapping_repository import (
    InMemorySavedMappingRepository,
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
from app.modules.transfer.domain.errors import (
    InvalidImportFileError,
    PlaceLookupUnavailableError,
)
from app.modules.transfer.domain.tabular import MAX_ADDRESS_LOOKUPS, ColumnMapping
from app.modules.transfer.ports.place_lookup import FoundPlace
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
        links=InMemorySourceLinkRepository(),
        imports=InMemoryItemImportRepository(),
        mappings=InMemorySavedMappingRepository(),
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


ADDRESS = (
    ColumnMapping(column="name", target="name"),
    ColumnMapping(column="address", target="found.address"),
)
LONDON = FoundPlace(lat=51.5074, lon=-0.1278, label="London, England")


class _Places:
    """A lookup that knows a few addresses, and counts what it was asked."""

    def __init__(self, *, down: bool = False) -> None:
        self.asked: list[str] = []
        self._down = down

    async def find(self, text: str) -> FoundPlace | None:
        self.asked.append(text)
        if self._down:
            raise PlaceLookupUnavailableError("busy")
        return LONDON if text.lower().startswith("london") else None


def _planner(t: Targets, places: _Places | None) -> PlanItemImport:
    return PlanItemImport(
        _repos(), InMemoryAccessGuard(), t.presets, t.graph, places=places
    )


async def test_an_address_column_is_looked_up_once_for_each_address(
    shared: Shared,
) -> None:
    """Spacing and case do not make a different address; the answer is kept."""
    t = await _with_type(shared)
    places = _Places()
    request = _request(
        "name,address",
        'A,London\nB,"  london "\nC,\n',
        ADDRESS,
    )

    await ImportItems(
        create_in_memory_transfer_uow(_repos()),
        InMemoryAccessGuard(),
        t.presets,
        t.graph,
        places=places,
    ).handle(request, ALICE)

    assert places.asked == ["London"]
    assert await _found(shared) == {
        "A": {
            "lat": 51.5074,
            "lon": -0.1278,
            "label": "London, England",
            "source": "lookup",
        },
        "B": {
            "lat": 51.5074,
            "lon": -0.1278,
            "label": "London, England",
            "source": "lookup",
        },
        "C": None,
    }


async def test_an_address_nothing_matches_names_the_row(shared: Shared) -> None:
    """The row is reported, not guessed at."""
    t = await _with_type(shared)
    request = _request("name,address", "A,London\nB,Atlantis\n", ADDRESS)

    plan = await _planner(t, _Places()).handle(request, ALICE)

    assert not plan.ready
    assert plan.blockers[0].reason == "Row 3, Found at: no place found for 'Atlantis'."


async def test_an_address_column_needs_the_lookup_to_be_on(shared: Shared) -> None:
    """Without a lookup service the mapping is refused."""
    t = await _with_type(shared)
    request = _request("name,address", "A,London\n", ADDRESS)

    with pytest.raises(InvalidImportFileError, match="Address lookup is not set up"):
        await _planner(t, None).handle(request, ALICE)


async def test_a_lookup_that_is_down_stops_the_plan(shared: Shared) -> None:
    """A service that cannot answer is not a missing place."""
    t = await _with_type(shared)
    request = _request("name,address", "A,London\n", ADDRESS)

    with pytest.raises(PlaceLookupUnavailableError):
        await _planner(t, _Places(down=True)).handle(request, ALICE)


async def test_too_many_different_addresses_are_refused(shared: Shared) -> None:
    """The service is asked once a second, so a file may only ask so many."""
    t = await _with_type(shared)
    rows = "".join(f"P{n},London {n}\n" for n in range(MAX_ADDRESS_LOOKUPS + 1))
    places = _Places()

    with pytest.raises(InvalidImportFileError, match="at most 50"):
        await _planner(t, places).handle(_request("name,address", rows, ADDRESS), ALICE)

    assert places.asked == []


async def test_a_file_with_no_address_column_never_asks(shared: Shared) -> None:
    """The lookup is only for files that need it, so none is needed otherwise."""
    t = await _with_type(shared)
    places = _Places()

    await _planner(t, places).handle(
        _request("name,latitude,longitude", "A,1,2\n", PAIR), ALICE
    )

    assert places.asked == []


@pytest.mark.parametrize(
    "extra",
    [
        ColumnMapping(column="where", target="found"),
        ColumnMapping(column="lat", target="found.lat"),
    ],
)
async def test_an_address_and_another_place_column_are_refused(
    shared: Shared, extra: ColumnMapping
) -> None:
    """A field is filled one way."""
    t = await _with_type(shared)
    request = _request(
        "name,address,where,lat,lon",
        "A,London,1 2,3,4\n",
        (
            *ADDRESS,
            extra,
            ColumnMapping(column="lon", target="found.lon"),
        ),
    )

    with pytest.raises(InvalidImportFileError):
        await _planner(t, _Places()).handle(request, ALICE)
