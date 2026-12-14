"""Areas: what one must be, and what counts as inside it."""

import json
import uuid
from pathlib import Path

import pytest

from app.modules.graph.domain.area import MAX_AREA_NAME, Area, InvalidAreaError
from app.modules.graph.domain.location import Box, box_of, in_outline
from app.shared_kernel.outline import MAX_OUTLINE_POINTS, Outline

_CONTRACT = json.loads(
    (
        Path(__file__).parents[5] / "shared" / "contracts" / "location-area.json"
    ).read_text(encoding="utf-8")
)
RING = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0))


def _outline(name: str) -> Outline:
    return tuple(
        tuple(tuple((lon, lat) for lon, lat in ring) for ring in polygon)
        for polygon in _CONTRACT["outlines"][name]
    )


@pytest.mark.parametrize(
    "case",
    _CONTRACT["cases"],
    ids=[f"{c['outline']} {c['lat']},{c['lon']}" for c in _CONTRACT["cases"]],
)
def test_inside_follows_the_contract(case: dict[str, object]) -> None:
    """The same cases the database is held to."""
    outline = _outline(str(case["outline"]))

    assert in_outline(case["lat"], case["lon"], outline) is case["inside"]  # type: ignore[arg-type]


def test_the_box_holds_every_polygon() -> None:
    """It is what narrows a search before the outline is tested."""
    assert box_of(_outline("two islands")) == Box(south=0, west=0, north=6, east=6)


def test_an_area_is_named_and_owned() -> None:
    """The name is tidied."""
    owner = uuid.uuid7()

    area = Area.create(owner_id=owner, name="  New Forest ", outline=((RING,),))

    assert (area.name, area.owner_id, area.outline) == ("New Forest", owner, ((RING,),))


@pytest.mark.parametrize(
    ("name", "outline"),
    [
        (" ", ((RING,),)),
        ("x" * (MAX_AREA_NAME + 1), ((RING,),)),
        ("a", ()),
        ("a", ((RING,), ())),
        ("a", ((RING[:2] + RING[:1],),)),
        ("a", ((((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)),),)),
        ("a", ((((0.0, 0.0), (181.0, 0.0), (1.0, 1.0), (0.0, 0.0)),),)),
        ("a", ((((0.0, 0.0),) * (MAX_OUTLINE_POINTS + 1),),)),
    ],
    ids=[
        "no name",
        "long name",
        "no polygons",
        "no rings",
        "two corners",
        "open",
        "off",
        "huge",
    ],
)
def test_what_is_not_an_area_is_refused(name: str, outline: Outline) -> None:
    """Saying why."""
    with pytest.raises(InvalidAreaError):
        Area.create(owner_id=uuid.uuid7(), name=name, outline=outline)
