"""Remove where a picture was taken from its file, without touching the picture.

GPS data is overwritten where it sits, so nothing else moves: the pixels, the camera
details and the file's size stay as they were. Covers the GPS block of EXIF (JPEG,
PNG, WEBP, TIFF, HEIC and AVIF) and GPS properties in uncompressed XMP.
"""

import re
import struct
import zlib
from itertools import chain
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

_EXIF_MARK = b"Exif\x00\x00"
_TIFF_HEADERS = (b"II*\x00", b"MM\x00*")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_GPS_IFD = 0x8825
_EXIF_IFD = 0x8769
_VERSION_ONLY = frozenset({0})
# Bytes per value of each TIFF field type.
_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}

_XMP_PACKET = re.compile(rb"<x:xmpmeta\b.*?</x:xmpmeta>", re.DOTALL)
_XMP_ATTRIBUTE = re.compile(
    rb"""[A-Za-z][\w-]*:(?:GPS|Gps)\w*\s*=\s*("[^"]*"|'[^']*')"""
)
_XMP_ELEMENT = re.compile(
    rb"<([A-Za-z][\w-]*:(?:GPS|Gps)\w*)\b[^>]*?(?:/>|>.*?</\1>)", re.DOTALL
)


def read_location(data: bytes) -> tuple[float, float] | None:
    """Return (latitude, longitude) from the picture's EXIF, or None.

    A location written only in XMP is not read, though `remove_location` removes it.
    """
    for base in _tiff_blocks(data):
        order = "<" if data[base : base + 2] == b"II" else ">"
        for gps in _gps_directories(data, base, order):
            point = _point(data, base, gps, order)
            if point is not None:
                return point
    return None


def remove_location(data: bytes) -> bytes | None:
    """Return the file without its location, or None if it holds none."""
    out = bytearray(data)
    found = False
    for base in _tiff_blocks(data):
        order = "<" if data[base : base + 2] == b"II" else ">"
        for gps in _gps_directories(data, base, order):
            found = _empty(out, base, gps, order) or found
    found = _clear_xmp(out) or found
    if not found:
        return None
    if data.startswith(_PNG_SIGNATURE):
        _repair_png_checksums(out)
    return bytes(out)


def _tiff_blocks(data: bytes) -> Iterator[int]:
    """Yield where each TIFF structure that may describe the picture starts."""
    starts: set[int] = {0}
    # JPEG, including the extra images some phones append, and HEIC.
    starts.update(m.end() for m in re.finditer(re.escape(_EXIF_MARK), data))
    if data.startswith(_PNG_SIGNATURE):
        starts.update(at for kind, at, _ in _png_chunks(data) if kind == b"eXIf")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        starts.update(m.end() + 4 for m in re.finditer(b"EXIF", data))
    if data[4:8] == b"ftyp":
        # HEIC and AVIF may store the block with no "Exif" mark before it.
        starts.update(
            m.start()
            for header in _TIFF_HEADERS
            for m in re.finditer(re.escape(header), data)
        )
    return (at for at in sorted(starts) if data[at : at + 4] in _TIFF_HEADERS)


def _entries(
    data: bytes | bytearray, base: int, offset: int, order: str
) -> list[tuple[int, int, int, int]]:
    """Return (position, tag, type, count) for each entry of one directory."""
    at = base + offset
    if offset < 8 or at + 2 > len(data):
        return []
    (total,) = struct.unpack_from(f"{order}H", data, at)
    if at + 2 + 12 * total > len(data):
        return []
    entries: list[tuple[int, int, int, int]] = []
    for position in range(at + 2, at + 2 + 12 * total, 12):
        tag, kind, count = struct.unpack_from(f"{order}HHI", data, position)
        entries.append((position, tag, kind, count))
    return entries


def _gps_directories(data: bytes | bytearray, base: int, order: str) -> list[int]:
    """Return where each GPS directory of the TIFF structure at `base` is."""
    if base + 8 > len(data):
        return []
    pending = [struct.unpack_from(f"{order}I", data, base + 4)[0]]
    seen: set[int] = set()
    found: list[int] = []
    while pending:
        offset = pending.pop()
        if offset in seen:
            continue
        seen.add(offset)
        entries = _entries(data, base, offset, order)
        for position, tag, _, _ in entries:
            if tag in {_GPS_IFD, _EXIF_IFD}:
                (child,) = struct.unpack_from(f"{order}I", data, position + 8)
                (pending if tag == _EXIF_IFD else found).append(child)
        if entries:
            after = entries[-1][0] + 12
            if after + 4 <= len(data):
                pending.append(struct.unpack_from(f"{order}I", data, after)[0])
    return found


def _point(
    data: bytes, base: int, offset: int, order: str
) -> tuple[float, float] | None:
    """Read tags 1 to 4 of a GPS directory as signed decimal degrees."""
    tags = {
        tag: position for position, tag, _, _ in _entries(data, base, offset, order)
    }
    if not tags.keys() >= {1, 2, 3, 4}:
        return None
    found = []
    for hemisphere, value, negative, limit in ((1, 2, b"S", 90), (3, 4, b"W", 180)):
        (start,) = struct.unpack_from(f"{order}I", data, tags[value] + 8)
        if base + start + 24 > len(data):
            return None
        parts = struct.unpack_from(f"{order}6I", data, base + start)
        if not all(parts[1::2]):
            return None
        degrees = sum(parts[i] / parts[i + 1] / 60 ** (i // 2) for i in range(0, 6, 2))
        if degrees > limit:
            return None
        sign = -1 if data[tags[hemisphere] + 8 :][:1] == negative else 1
        found.append(round(sign * degrees, 6))
    return found[0], found[1]


def _empty(data: bytearray, base: int, offset: int, order: str) -> bool:
    """Zero one GPS directory and its values; True if it said more than a version."""
    entries = _entries(data, base, offset, order)
    if not entries:
        return False
    for position, _, kind, count in entries:
        size = _TYPE_SIZES.get(kind, 1) * count
        if size > 4:
            (value,) = struct.unpack_from(f"{order}I", data, position + 8)
            _fill(data, base + value, size, 0)
    # The count, the entries and the next-directory offset: an empty directory.
    _fill(data, base + offset, 2 + 12 * len(entries) + 4, 0)
    return not {tag for _, tag, _, _ in entries} <= _VERSION_ONLY


def _fill(data: bytearray, start: int, length: int, byte: int) -> None:
    """Overwrite a run of bytes, never growing the file."""
    end = min(start + length, len(data))
    if start < end:
        data[start:end] = bytes([byte]) * (end - start)


def _clear_xmp(data: bytearray) -> bool:
    """Blank GPS properties inside XMP packets with spaces."""
    spans = [
        (packet.start() + match.start(), packet.start() + match.end())
        for packet in _XMP_PACKET.finditer(bytes(data))
        for match in chain(
            _XMP_ATTRIBUTE.finditer(packet.group()),
            _XMP_ELEMENT.finditer(packet.group()),
        )
    ]
    for start, end in spans:
        _fill(data, start, end - start, ord(" "))
    return bool(spans)


def _png_chunks(data: bytes) -> Iterator[tuple[bytes, int, int]]:
    """Yield (type, data position, length) for each complete PNG chunk."""
    at = len(_PNG_SIGNATURE)
    while at + 12 <= len(data):
        (length,) = struct.unpack_from(">I", data, at)
        if at + 12 + length > len(data):
            return
        yield data[at + 4 : at + 8], at + 8, length
        at += 12 + length


def _repair_png_checksums(data: bytearray) -> None:
    """Recompute each chunk's checksum after the edits."""
    for _, start, length in list(_png_chunks(bytes(data))):
        checksum = zlib.crc32(bytes(data[start - 4 : start + length]))
        struct.pack_into(">I", data, start + length, checksum)
