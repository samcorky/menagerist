"""Keeping the outline of each place a source's values are about to write."""

from typing import TYPE_CHECKING

from app.modules.enrichment.domain.conversion import TargetKind

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.modules.enrichment.ports.area_outlines import AreaOutlines


async def with_outlines(
    values: Mapping[str, object],
    item: ItemSnapshot,
    outlines: AreaOutlines | None,
) -> dict[str, object]:
    """Return `values` with an outline on each named place that has one.

    The outline the item holds for the same point is kept, so writing the place again
    does not lose it or ask for it twice.
    """
    drawn = dict(values)
    for target, value in values.items():
        if item.fields[target].kind is not TargetKind.LOCATION:
            continue
        if isinstance(value, dict) and (
            area := await _area(value, item.current(target), outlines)
        ):
            drawn[target] = {**value, "area": area}
    return drawn


async def _area(
    place: dict[str, object], held: object, outlines: AreaOutlines | None
) -> object:
    lat, lon, label = place.get("lat"), place.get("lon"), place.get("label")
    same = isinstance(held, dict) and (held.get("lat"), held.get("lon")) == (lat, lon)
    if same and isinstance(held, dict) and (kept := held.get("area")):
        return kept
    if outlines is None or not isinstance(label, str):
        return None
    if not isinstance(lat, float | int) or not isinstance(lon, float | int):
        return None
    outline = await outlines.around(label, lat, lon)
    if outline is None:
        return None
    return [[[list(corner) for corner in ring] for ring in part] for part in outline]
