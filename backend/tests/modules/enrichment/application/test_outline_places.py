"""Outlines kept with the places a source's values write."""

from datetime import UTC, datetime
from typing import cast

from app.modules.enrichment.adapters.persistence.in_memory_area_outlines import (
    InMemoryAreaOutlines,
)
from app.modules.enrichment.application.outline_places import with_outlines
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot

_OUTLINE = ((((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0)),),)
_DRAWN = [[[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 0.0]]]]
_TOWN = {"lat": 0.5, "lon": 0.7, "label": "Town", "source": "lookup"}


def _item(**attributes: object) -> ItemSnapshot:
    return ItemSnapshot(
        name="Someone",
        description=None,
        tags=[],
        attributes=attributes,
        version=datetime(2026, 12, 14, tzinfo=UTC),
        fields={
            "born": FieldInfo(kind=TargetKind.LOCATION, label="Born"),
            "died": FieldInfo(kind=TargetKind.LOCATION, label="Died"),
            "nick": FieldInfo(kind=TargetKind.TEXT, label="Nickname"),
        },
    )


async def test_a_named_place_is_written_with_its_outline() -> None:
    """Only places are drawn, and one with none is left as it is."""
    outlines = InMemoryAreaOutlines({"Town": _OUTLINE})
    elsewhere = {"lat": 5.0, "lon": 5.0, "label": "Nowhere"}

    values = await with_outlines(
        {"born": _TOWN, "died": elsewhere, "nick": "Town"}, _item(), outlines
    )

    assert values == {
        "born": {**_TOWN, "area": _DRAWN},
        "died": elsewhere,
        "nick": "Town",
    }


async def test_the_outline_already_held_for_the_point_is_kept() -> None:
    """Writing the same place again neither loses it nor asks again."""
    outlines = InMemoryAreaOutlines()
    item = _item(born={**_TOWN, "area": _DRAWN})

    values = await with_outlines({"born": _TOWN}, item, outlines)

    assert cast("dict[str, object]", values["born"])["area"] == _DRAWN
    assert outlines.asked == []


async def test_a_place_that_moved_loses_the_old_outline() -> None:
    """Nothing is asked for a point with no name, or when nothing can be asked."""
    item = _item(born={**_TOWN, "area": _DRAWN})
    moved = {"lat": 2.0, "lon": 2.0}
    outlines = InMemoryAreaOutlines()

    assert await with_outlines({"born": moved}, item, outlines) == {"born": moved}
    assert await with_outlines({"born": _TOWN}, _item(), None) == {"born": _TOWN}
    unplaced = {"label": "Town"}
    assert await with_outlines({"born": unplaced}, item, outlines) == {"born": unplaced}
    assert outlines.asked == []
