"""Taking a picture's location out of its file leaves everything else alone."""

import io
import struct

import pytest
from PIL import Image

from app.modules.media.adapters.imaging.location_metadata import (
    read_location,
    remove_location,
)
from app.modules.media.adapters.imaging.pillow_processor import PillowImageProcessor

GPS = 0x8825
MODEL = 0x0110
# Latitude and longitude, as degrees, minutes and seconds.
PLACE = {1: "N", 2: (51.0, 30.0, 26.0), 3: "W", 4: (0.0, 7.0, 39.0)}


def _exif() -> bytes:
    exif = Image.Exif()
    exif[MODEL] = "Test camera"
    exif[GPS] = PLACE
    return exif.tobytes()


def _picture(fmt: str, **options: object) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 10, 20)).save(buffer, fmt, **options)
    return buffer.getvalue()


def _read(data: bytes) -> tuple[dict[int, object], object, bytes]:
    image = Image.open(io.BytesIO(data))
    image.load()
    exif = image.getexif()
    return dict(exif.get_ifd(GPS)), exif.get(MODEL), image.convert("RGB").tobytes()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "TIFF", "AVIF"])
def test_the_location_goes_and_the_rest_stays(fmt: str) -> None:
    """Same size, same pixels, same camera, no GPS."""
    original = _picture(fmt, exif=_exif())
    gps, model, pixels = _read(original)
    assert gps

    stripped = remove_location(original)

    assert stripped is not None
    assert len(stripped) == len(original)
    assert _read(stripped) == ({}, model, pixels)
    assert remove_location(stripped) is None


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_a_picture_with_no_location_is_left_alone(fmt: str) -> None:
    """None says there was nothing to remove."""
    exif = Image.Exif()
    exif[MODEL] = "Test camera"

    assert remove_location(_picture(fmt, exif=exif.tobytes())) is None
    assert remove_location(_picture(fmt)) is None


def test_a_gps_block_naming_only_its_version_is_not_a_location() -> None:
    """Some cameras write the block with no fix."""
    exif = Image.Exif()
    exif[GPS] = {0: b"\x02\x03\x00\x00"}

    assert remove_location(_picture("JPEG", exif=exif.tobytes())) is None


def test_gps_in_xmp_is_blanked() -> None:
    """Both ways XMP writes a property."""
    xmp = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description '
        + b'exif:GPSLatitude="51,30.4N" tiff:Model="Kept">'
        + b"<exif:GPSLongitude>0,7.6W</exif:GPSLongitude>"
        + b"<drone-dji:GpsLatitude/></rdf:Description></rdf:RDF></x:xmpmeta>"
    )
    original = _picture("JPEG", xmp=xmp)

    stripped = remove_location(original)

    assert stripped is not None
    assert len(stripped) == len(original)
    assert b"GPS" not in stripped
    assert b"Gps" not in stripped
    assert b'tiff:Model="Kept"' in stripped
    Image.open(io.BytesIO(stripped)).load()


@pytest.mark.parametrize("mark", [b"Exif\x00\x00", b""])
def test_heic_blocks_are_found_with_or_without_their_mark(mark: bytes) -> None:
    """HEIC keeps the same TIFF structure inside its own container."""
    block = _exif().removeprefix(b"Exif\x00\x00")
    original = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00" + mark + block

    stripped = remove_location(original)

    assert stripped is not None
    assert remove_location(stripped) is None


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a picture",
        b"II*\x00",
        # A directory offset past the end, and one that claims too many entries.
        b"II*\x00" + struct.pack("<I", 999),
        b"II*\x00" + struct.pack("<IH", 8, 500),
        # A directory that is its own successor.
        b"II*\x00" + struct.pack("<IHHHIII", 8, 1, 1, 3, 1, 0, 8),
        # A GPS pointer that leads nowhere.
        b"II*\x00" + struct.pack("<IHHHIII", 8, 1, GPS, 4, 1, 4000, 0),
        b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 50) + b"eXIf",
    ],
)
def test_a_broken_file_is_left_alone(data: bytes) -> None:
    """Nothing raises, and nothing is rewritten."""
    assert remove_location(data) is None


def test_thumbnails_never_carry_a_location() -> None:
    """Whatever the preference, only the original can say where it was taken."""
    thumbnail = PillowImageProcessor.generate_thumbnail(_picture("JPEG", exif=_exif()))

    assert thumbnail is not None
    assert _read(thumbnail.data)[0] == {}


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "TIFF", "AVIF"])
def test_the_location_is_read_as_decimal_degrees(fmt: str) -> None:
    """West of Greenwich is negative; once removed there is nothing to read."""
    original = _picture(fmt, exif=_exif())

    assert read_location(original) == (51.507222, -0.1275)
    stripped = remove_location(original)
    assert stripped is not None
    assert read_location(stripped) is None


@pytest.mark.parametrize(
    "place",
    [
        {1: "N", 2: (51.0, 30.0, 0.0)},
        {1: "N", 2: (95.0, 0.0, 0.0), 3: "E", 4: (1.0, 0.0, 0.0)},
    ],
)
def test_half_a_fix_or_an_impossible_one_is_not_read(
    place: dict[int, object],
) -> None:
    """Better no location than a wrong one."""
    exif = Image.Exif()
    exif[GPS] = place

    assert read_location(_picture("JPEG", exif=exif.tobytes())) is None


def test_a_value_that_runs_off_the_end_is_not_read() -> None:
    """Truncated files do not raise."""
    original = _picture("TIFF", exif=_exif())

    for cut in range(0, len(original), 7):
        read_location(original[:cut])
        remove_location(original[:cut])
