"""A record read as the release of the region a person's copy is from."""

from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
    Localisation,
    RegionalRelease,
)
from app.modules.enrichment.domain.regions import localise, region_named
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot

RECORD = EnrichedRecord(
    external_id="1029",
    kind="game",
    fields={"title": "Ocarina of Time", "release_date": "1998-11-21"},
    image="us",
    releases=(
        RegionalRelease(region="japan", date="1998-11-21", platform="Nintendo 64"),
        RegionalRelease(region="europe", date="1998-12-11", platform="Nintendo 64"),
        RegionalRelease(region="europe", date="2007-02-23", platform="Wii"),
        RegionalRelease(region="worldwide", date="2015-07-02"),
    ),
    localisations=(
        Localisation(region="europe", image="eu"),
        Localisation(region="japan", title="Toki no Ocarina", image="jp"),
    ),
)


def item(region: object, platform: object = None) -> ItemSnapshot:
    """A game on the shelf, saying where its copy is from and what it runs on."""
    held = {"region": region, "platform": platform}
    return ItemSnapshot(
        name="Zelda",
        description=None,
        tags=[],
        attributes={key: value for key, value in held.items() if value is not None},
        version=datetime(2026, 1, 1, tzinfo=UTC),
        fields={
            "region": FieldInfo(label="Region", kind=TargetKind.TEXT),
            "platform": FieldInfo(label="Platform", kind=TargetKind.TEXT),
        },
    )


@pytest.mark.parametrize(
    ("written", "region"),
    [
        ("PAL", "europe"),
        (" ntsc-u ", "north_america"),
        ("NTSC-U/C", "north_america"),
        ("PAL (Europe)", "europe"),
        ("Japan", "japan"),
        ("Shelf 3", None),
    ],
)
def test_a_region_is_known_however_it_is_written(
    written: str, region: str | None
) -> None:
    """Collectors write the video standard or the country as often as the region."""
    assert region_named(written) == region


@pytest.mark.parametrize(
    ("region", "platform", "title", "date", "image"),
    [
        ("Japan", None, "Toki no Ocarina", "1998-11-21", "jp"),
        ("PAL", None, "Ocarina of Time", "1998-12-11", "eu"),
        ("PAL", "Wii", "Ocarina of Time", "2007-02-23", "eu"),
        ("PAL", ["Wii"], "Ocarina of Time", "2007-02-23", "eu"),
        ("PAL", "Dreamcast", "Ocarina of Time", "1998-12-11", "eu"),
        ("Australia", None, "Ocarina of Time", "1998-12-11", "eu"),
        ("Brazil", None, "Ocarina of Time", "2015-07-02", "us"),
    ],
)
def test_the_record_is_read_as_that_regions_release(
    region: str, platform: object, title: str, date: str, image: str
) -> None:
    """Its date on the item's platform, and its title and cover where it has them."""
    found = localise(RECORD, item(region, platform))

    assert (found.fields["title"], found.fields["release_date"], found.image) == (
        title,
        date,
        image,
    )


def test_a_record_is_left_as_it_is_without_a_region_to_read_it_by() -> None:
    """No region said, an unknown one, or a source that gives nothing by region."""
    assert localise(RECORD, item(None)) is RECORD
    assert localise(RECORD, item("Shelf 3")) is RECORD
    plain = EnrichedRecord(external_id="1", kind="game", fields={})
    assert localise(plain, item("Japan")) is plain
    nowhere = EnrichedRecord(
        external_id="1",
        kind="game",
        fields={"title": "Same"},
        releases=(RegionalRelease(region="japan", date="2000-01-01"),),
    )
    assert localise(nowhere, item("Brazil")).fields == {"title": "Same"}
    bare = ItemSnapshot(
        name="x", description=None, tags=[], attributes={}, version=datetime.now(UTC)
    )
    assert localise(RECORD, bare) is RECORD
