"""Which region's release a person's copy is, and what that changes in a record.

A source may give a release date per region and platform, and a title and box art per
region. An item says which region its copy is from in a field called Region; the record
is then read as that release: its date (on the item's platform, where a field called
Platform says), and its title and cover where the region has its own. Plain functions
with no I/O.
"""

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import EnrichedRecord, Localisation
    from app.modules.enrichment.domain.review import ItemSnapshot

# What a person may write for each region a source names.
_WRITTEN: Final = {
    "europe": ("europe", "eu", "pal", "uk", "united kingdom"),
    "north_america": ("north america", "usa", "us", "ntsc-u", "ntsc-u/c"),
    "japan": ("japan", "jp", "jpn", "ntsc-j"),
    "australia": ("australia",),
    "new_zealand": ("new zealand",),
    "korea": ("korea", "south korea"),
    "china": ("china",),
    "asia": ("asia",),
    "brazil": ("brazil",),
}
_REGIONS: Final = {name: key for key, names in _WRITTEN.items() for name in names}
# Regions sold Europe's boxes, used where the source has nothing of their own.
_AS_EUROPE: Final = frozenset({"australia", "new_zealand"})
_WORLDWIDE: Final = "worldwide"
# "PAL (Europe)" and "PAL / UK" name a region as much as "PAL" does.
_PARTS: Final = re.compile(r"[(),]| / ")


def region_named(text: str) -> str | None:
    """The source's key for the region `text` names, or None."""
    for part in (text, *_PARTS.split(text)):
        if found := _REGIONS.get(part.strip().casefold()):
            return found
    return None


def localise(record: EnrichedRecord, item: ItemSnapshot) -> EnrichedRecord:
    """Return `record` as the release of the item's region, where it says one."""
    if not (record.releases or record.localisations):
        return record
    region = next(filter(None, map(region_named, _held(item, "region"))), None)
    if region is None:
        return record
    wanted = (region, "europe") if region in _AS_EUROPE else (region,)
    fields = dict(record.fields)
    if released := _released(record, (*wanted, _WORLDWIDE), _held(item, "platform")):
        fields["release_date"] = released
    local = _local(record, wanted)
    if local is not None and local.title:
        fields["title"] = local.title
    image = local.image if local is not None and local.image else record.image
    return replace(record, fields=fields, image=image)


def _held(item: ItemSnapshot, name: str) -> list[str]:
    """What the item's field called `name` holds, as texts."""
    for key, field in item.fields.items():
        if name in (key.casefold(), field.label.casefold()):
            value = item.attributes.get(key)
            values = value if isinstance(value, list) else [value]
            return [one for one in values if isinstance(one, str)]
    return []


def _released(
    record: EnrichedRecord, regions: tuple[str, ...], platforms: list[str]
) -> str | None:
    """The first date in the first of `regions` that has one, on these platforms."""
    owned = {platform.casefold() for platform in platforms}
    there = [r for r in record.releases if (r.platform or "").casefold() in owned]
    for region in regions:
        dates = [r.date for r in there or record.releases if r.region == region]
        if dates:
            return min(dates)
    return None


def _local(record: EnrichedRecord, regions: tuple[str, ...]) -> Localisation | None:
    by_region = {local.region: local for local in record.localisations}
    return next((by_region[r] for r in regions if r in by_region), None)
