"""A fetched record as JSON, the way the source cache and an item's link keep it."""

from datetime import datetime
from typing import Any

from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
    Localisation,
    RegionalRelease,
)


def dump_record(record: EnrichedRecord) -> dict[str, Any]:
    """Write a record as JSON, with when it was read."""
    return {
        "read_at": record.read_at.isoformat() if record.read_at else None,
        "external_id": record.external_id,
        "kind": record.kind,
        "fields": dict(record.fields),
        "identifiers": list(record.identifiers),
        "image": record.image,
        "releases": [[r.region, r.date, r.platform] for r in record.releases],
        "localisations": [
            [one.region, one.title, one.image] for one in record.localisations
        ],
    }


def load_record(value: object) -> EnrichedRecord | None:
    """Read a record written by `dump_record`, or None if it is not one.

    One written before pictures or its read time were kept says nothing about them,
    so it is not taken to have none: it reads as None and is asked for again.
    """
    if not isinstance(value, dict):
        return None
    external_id, kind, fields = (
        value.get("external_id"),
        value.get("kind"),
        value.get("fields"),
    )
    if not (
        isinstance(external_id, str)
        and isinstance(kind, str)
        and isinstance(fields, dict)
    ):
        return None
    if "image" not in value or (read_at := _when(value.get("read_at"))) is None:
        return None
    image = value["image"]
    return EnrichedRecord(
        read_at=read_at,
        external_id=external_id,
        kind=kind,
        fields=fields,
        identifiers=_strings(value.get("identifiers")),
        image=image if isinstance(image, str) else None,
        releases=tuple(
            RegionalRelease(region=region, date=date, platform=platform)
            for region, date, platform in _triples(value.get("releases"))
            if region and date
        ),
        localisations=tuple(
            Localisation(region=region, title=title, image=picture)
            for region, title, picture in _triples(value.get("localisations"))
            if region
        ),
    )


def _strings(value: object) -> tuple[str, ...]:
    """The texts of a stored list; anything else in it is dropped."""
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _when(value: object) -> datetime | None:
    """Read a stored time, or None if it is missing or not one."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _triples(value: object) -> list[tuple[str | None, ...]]:
    """Each stored row of three, anything that is not a text read as None."""
    rows = value if isinstance(value, list) else []
    return [
        tuple(part if isinstance(part, str) else None for part in row)
        for row in rows
        if isinstance(row, list) and len(row) == 3
    ]
