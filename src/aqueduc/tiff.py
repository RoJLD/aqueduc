"""A window of a very large GeoTIFF, read through a function that gives any part of the file: only the blocks the window
touches are asked for. One band, uncompressed or deflate, on a sphere or an ellipsoid's equirectangular grid."""

from __future__ import annotations

import math
import struct
import sys
import zlib
from array import array
from collections.abc import Callable, Iterable
from dataclasses import dataclass

Read = Callable[[list[tuple[int, int]]], Iterable[bytes]]  # (offset, length) of each part, in order
HEAD = 64 * 1024
MAX_TAG = 32 * 1024 * 1024  # the table of the blocks of a very large file
SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
CODES = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I", 16: "Q", 17: "q", 18: "Q"}
KINDS = {(8, 1): "B", (16, 1): "H", (16, 2): "h", (32, 1): "I", (32, 2): "i", (32, 3): "f"}
MODEL, PROJECTED, METHOD, RADIUS, PARALLEL, MERIDIAN = 1024, 1, 3075, 2057, 3078, 3080
EQUIRECTANGULAR = 17


class TiffError(ValueError):
    """A file this reader cannot use; it says why."""


@dataclass(frozen=True)
class Tiff:
    width: int
    height: int
    kind: str  # the letter of ``array``
    order: str
    compression: int
    predictor: int
    block: tuple[int, int]  # columns, rows
    offsets: tuple[int, ...]
    counts: tuple[int, ...]
    scale: tuple[float, float]  # metres of the grid per pixel
    corner: tuple[float, float]  # of the first pixel, its outer corner, in metres of the grid
    nodata: float | None
    radius: float
    parallel: float
    meridian: float

    def pixel(self, lon: float, lat: float) -> tuple[float, float]:
        """Column and row of a place, in pixels from the outer corner."""
        x = self.radius * math.radians(lon - self.meridian) * math.cos(math.radians(self.parallel))
        y = self.radius * math.radians(lat)
        return (x - self.corner[0]) / self.scale[0], (self.corner[1] - y) / self.scale[1]

    def ground(self, lat: float) -> tuple[float, float]:
        """Metres on the ground that one pixel covers there, eastward and northward: the grid stretches the first."""
        return self.scale[0] * math.cos(math.radians(lat)) / math.cos(math.radians(self.parallel)), self.scale[1]


def _one(read: Read, at: int, size: int) -> bytes:
    return next(iter(read([(at, size)])))


def _tags(read: Read) -> tuple[str, dict[int, tuple]]:
    head = _one(read, 0, HEAD)
    order = {b"II": "<", b"MM": ">"}.get(head[:2])
    if not order:
        raise TiffError("not a TIFF file")
    version = struct.unpack_from(order + "H", head, 2)[0]
    if version not in (42, 43):
        raise TiffError("not a TIFF file")
    big = version == 43
    at = struct.unpack_from(order + ("Q" if big else "I"), head, 8 if big else 4)[0]
    room = head if at + 8 <= len(head) else b""
    base = 0
    if not room:
        room, base = _one(read, at, HEAD), at
    count = struct.unpack_from(order + ("Q" if big else "H"), room, at - base)[0]
    if count > 512:
        raise TiffError("too many tags")
    entry, first = (20, 8) if big else (12, 2)
    if at - base + first + count * entry > len(room):
        room, base = _one(read, at, first + count * entry), at
    tags = {}
    for i in range(count):
        p = at - base + first + i * entry
        tag, code, n = struct.unpack_from(order + ("HHQ" if big else "HHI"), room, p)
        inline, size = p + (12 if big else 8), SIZES.get(code, 0) * n
        if not size or size > MAX_TAG:
            continue
        if size <= (8 if big else 4):
            raw = room[inline:inline + size]
        else:
            where = struct.unpack_from(order + ("Q" if big else "I"), room, inline)[0]
            raw = head[where:where + size] if where + size <= len(head) else _one(read, where, size)
        if code == 2:
            tags[tag] = (raw.rstrip(b"\0").decode("latin-1"),)
        elif code in CODES:
            tags[tag] = struct.unpack(f"{order}{n}{CODES[code]}", raw)
    return order, tags


def _keys(tags: dict[int, tuple]) -> dict[int, float]:
    raw, reals, out = tags.get(34735, ()), tags.get(34736, ()), {}
    for i in range(4, len(raw) - 3, 4):
        key, where, n, value = raw[i:i + 4]
        if where == 0:
            out[key] = value
        elif where == 34736 and n and value < len(reals):
            out[key] = reals[value]
    return out


def _nodata(tags: dict[int, tuple]) -> float | None:
    try:
        return float(tags[42113][0])
    except (KeyError, ValueError):
        return None


def load(read: Read) -> Tiff:
    order, tags = _tags(read)

    def tag(n: int, default=None):
        if n not in tags and default is None:
            raise TiffError(f"tag {n} is missing")
        return tags[n][0] if n in tags else default
    kind = KINDS.get((tag(258, 1), tag(339, 1)))
    if tag(277, 1) != 1 or not kind:
        raise TiffError("not one band of a known kind of number")
    if tag(259, 1) not in (1, 8, 32946):
        raise TiffError(f"compression {tag(259)} is not read")
    if tag(317, 1) not in ((1, 2) if kind == "B" else (1,)):
        raise TiffError(f"predictor {tag(317)} is not read")
    if 33550 not in tags or 33922 not in tags:
        raise TiffError("not placed on a planet")
    keys = _keys(tags)
    if keys.get(MODEL) != PROJECTED or keys.get(METHOD) != EQUIRECTANGULAR or not keys.get(RADIUS):
        raise TiffError("not an equirectangular grid that says its radius")
    tiled = 324 in tags
    width, height = tag(256), tag(257)
    block = (tag(322), tag(323)) if tiled else (width, min(tag(278, height), height))
    offsets, counts = (tags.get(n, ()) for n in ((324, 325) if tiled else (273, 279)))
    need = math.ceil(width / block[0]) * math.ceil(height / block[1])
    if len(offsets) != need or len(counts) != need:
        raise TiffError("its table of blocks is not whole")
    tie, scale = tags[33922], tags[33550]
    half = 0.5 if keys.get(1025) == 2 else 0.0  # the point of a pixel is its middle
    corner = (tie[3] - (tie[0] + half) * scale[0], tie[4] + (tie[1] + half) * scale[1])
    return Tiff(width, height, kind, order, tag(259, 1), tag(317, 1), block, offsets, counts, (scale[0], scale[1]),
                corner, _nodata(tags), keys[RADIUS], keys.get(PARALLEL, 0.0), keys.get(MERIDIAN, 0.0))


def _unpack(t: Tiff, raw: bytes, rows: int) -> array:
    size = t.block[0] * rows * array(t.kind).itemsize
    if t.compression != 1:
        raw = zlib.decompressobj().decompress(raw, size)
    if len(raw) < size:
        raise TiffError("a block is cut short")
    out = array(t.kind, raw[:size])
    if (t.order == "<") != (sys.byteorder == "little"):
        out.byteswap()
    if t.predictor == 2:
        for r in range(0, len(out), t.block[0]):
            last = 0
            for i in range(r, r + t.block[0]):
                last = out[i] = (out[i] + last) & 255
    return out


def rows(t: Tiff, read: Read, left: int, right: int, wanted: list[int]) -> dict[int, array]:
    """The pixels from ``left`` to ``right`` (not included) of each row wanted."""
    if not (0 <= left < right <= t.width) or not wanted or min(wanted) < 0 or max(wanted) >= t.height:
        raise TiffError("the window leaves the map")
    wide, high = t.block
    across, first, last = math.ceil(t.width / wide), left // wide, (right - 1) // wide
    lines = sorted(set(wanted))
    by_band: dict[int, list[int]] = {}
    for r in lines:
        by_band.setdefault(r // high, []).append(r)
    out = {r: array(t.kind, bytes((right - left) * array(t.kind).itemsize)) for r in lines}
    blocks = [(band, col) for band in by_band for col in range(first, last + 1)]
    parts = [(t.offsets[b * across + c], t.counts[b * across + c]) for b, c in blocks]
    if any(n == 0 for _, n in parts):
        raise TiffError("the window has a hole")
    for (band, col), raw in zip(blocks, read(parts), strict=True):
        # The last strip is as short as the map; a tile is always whole.
        tall = min(high, t.height - band * high) if wide == t.width else high
        pixels = _unpack(t, raw, tall)
        a, b = max(left, col * wide), min(right, (col + 1) * wide)
        for r in by_band[band]:
            at = (r - band * high) * wide - col * wide
            out[r][a - left:b - left] = pixels[at + a:at + b]
    return out
