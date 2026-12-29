"""A piece of a planet, at its true size: relief and picture cut out of maps too large to be downloaded.

A map is asked for by one TOML file, ``<HUB_DATA>/etl/maps/<name>.toml`` (``examples/maps/`` has one). Only the parts of
each GeoTIFF that the piece touches are read, by HTTP ranges. ``<HUB_DATA>/etl/shared/<usage>/cartes/<name>/``
then holds ``carte.json`` and, for each square, its relief and its picture. The squares are in metres on
the ground: x to the east, y to the south, from the north-west corner. A piece
with a hole is refused, unless the square says ``holes = true``: what is missing is then NaN, and never filled in.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import http.client
import json
import math
import operator
import os
import re
import shutil
import ssl
import struct
import sys
import time
import tomllib
import urllib.parse
import urllib.request
import zlib
from array import array
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__, tiff
from .feed import OWNER, USAGES, SetupError, stamp, write_json
from .raw import TIMEOUT, TRIES, FetchError

VERSION = 1
TOPIC = "cartes"
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_TOML = 64 * 1024
SAID = ("source", "licence", "proof", "credit")
KEYS = {"map", "name", "planet", "usage", "read_on", "lat", "lon", "max_mb", "relief", "picture", "squares", *SAID}
SQUARE = {"name", "size", "relief_step", "picture_step", "picture_tile", "holes"}
MAX_SIDE = 8193  # points on a side
NEAR, PART = 64 * 1024, 16 * 1024 * 1024  # parts closer than this are asked for together, up to that much
AT_ONCE = 6  # connections to one host
PAUSE = 3
MOVED = (301, 302, 303, 307, 308)
PASSING = (500, 502, 503, 504)  # answers worth asking again


def address(url: str) -> tuple[str, str]:
    """The host and the path of a file, https alone; an address with a key in it is refused."""
    at = urllib.parse.urlsplit(url)
    if at.scheme != "https" or not at.hostname or at.username or at.query or at.port:
        raise SetupError("a map is read at an https address, without a key")
    return at.hostname, urllib.parse.quote(at.path, safe="/%")


def _connect(host: str) -> http.client.HTTPSConnection:
    """Through the proxy this computer is set to use, if any, as the other sources."""
    proxy = urllib.request.getproxies().get("https")
    context = ssl.create_default_context()
    if not proxy or urllib.request.proxy_bypass(host):
        return http.client.HTTPSConnection(host, timeout=TIMEOUT, context=context)
    by = urllib.parse.urlsplit(proxy if "://" in proxy else f"http://{proxy}")
    link = http.client.HTTPSConnection(by.hostname or "", by.port or 80, timeout=TIMEOUT, context=context)
    who = base64.b64encode(f"{urllib.parse.unquote(by.username)}:{urllib.parse.unquote(by.password or '')}".encode()
                           ).decode() if by.username else ""
    link.set_tunnel(host, 443, {"Proxy-Authorization": f"Basic {who}"} if who else {})
    return link


class Remote:
    """Any part of one public file, as long as it is the same file. Never more than ``most``."""

    def __init__(self, url: str, most: int, connect: Callable[..., http.client.HTTPConnection] | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.left, self._moves = most, 3
        self._go(url)
        self._open = connect or _connect
        self._sleep, self._links, self.mark, self.size = sleep, [], "", 0

    def _go(self, url: str) -> None:
        self.host, self._path = address(url)

    def close(self) -> None:
        while self._links:
            self._links.pop().close()

    def _ask(self, at: int, size: int) -> bytes:
        """One request, over a connection left free by another or a new one; it is kept only when all went well."""
        link = self._links.pop() if self._links else self._open(self.host)
        good = False
        try:
            head = {"User-Agent": f"aqueduc/{__version__}", "Range": f"bytes={at}-{at + size - 1}"}
            link.request("GET", self._path, headers=head)
            r = link.getresponse()
            if r.status in MOVED and self._moves:  # the publisher keeps its files at another address
                self._moves -= 1
                self._go(urllib.parse.urljoin(f"https://{self.host}{self._path}", r.getheader("Location") or ""))
                return self._ask(at, size)
            if r.status != http.client.PARTIAL_CONTENT:  # the body may be the whole file: it is not read
                raise FetchError(f"{self.host}: HTTP {r.status} for a part of the file", stop=r.status not in PASSING)
            whole = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", r.getheader("Content-Range") or "")
            if not whole or int(whole[1]) != at:
                raise FetchError(f"{self.host}: not the part asked for", stop=True)
            now = (r.getheader("ETag") or r.getheader("Last-Modified") or "", int(whole[2]))
            if (self.mark, self.size) not in (("", 0), now):
                raise FetchError(f"{self.host}: the file changed while it was read", stop=True)
            self.mark, self.size = now
            body = r.read(size)
            if len(body) != min(size, self.size - at):
                raise http.client.IncompleteRead(body)
            good = True
            return body
        finally:
            if good:
                self._links.append(link)
            else:
                link.close()

    def part(self, at: int, size: int) -> bytes:
        for left in range(TRIES, -1, -1):
            try:
                return self._ask(at, size)
            except (http.client.HTTPException, OSError, FetchError) as e:
                if isinstance(e, FetchError) and e.stop:
                    raise
                if not left:
                    raise FetchError(f"{self.host}: {type(e).__name__}") from None
                self._sleep(PAUSE)
        raise AssertionError  # never reached

    def read(self, parts: list[tuple[int, int]]) -> Iterator[bytes]:
        """Each part, in the order given; those that follow closely are one request, and a few are asked for at once."""
        groups: list[list[tuple[int, int]]] = []
        for one in parts:
            if groups and sum(groups[-1][-1]) <= one[0] <= sum(groups[-1][-1]) + NEAR \
                    and sum(one) - groups[-1][0][0] <= PART:
                groups[-1].append(one)
            else:
                groups.append([one])
        spans = [(g[0][0], sum(g[-1]) - g[0][0]) for g in groups]
        self.left -= sum(n for _, n in spans)
        if self.left < 0:
            raise FetchError(f"{self.host}: more than max_mb", stop=True)
        if len(groups) == 1:
            yield from self._split(groups[0], self.part(*spans[0]))
            return
        with ThreadPoolExecutor(AT_ONCE) as pool:
            ahead = deque()
            try:
                for i, group in enumerate(groups):
                    while len(ahead) < 2 * AT_ONCE and i + len(ahead) < len(groups):  # never held whole
                        ahead.append(pool.submit(self.part, *spans[i + len(ahead)]))
                    yield from self._split(group, ahead.popleft().result())
            finally:
                for later in ahead:
                    later.cancel()

    @staticmethod
    def _split(group: list[tuple[int, int]], body: bytes) -> list[bytes]:
        return [body[a - group[0][0]:a - group[0][0] + n] for a, n in group]


def _number(raw: dict, key: str, least: float, most: float) -> float:
    v = raw.get(key)
    if isinstance(v, bool) or not isinstance(v, int | float) or not least <= v <= most:
        raise SetupError(f"{key} must be a number from {least} to {most}")
    return v


def _square(raw: object, seen: set[str]) -> dict:
    if not isinstance(raw, dict) or set(raw) | {"holes"} != SQUARE or type(raw.get("holes", False)) is not bool:
        raise SetupError(f"a square says {', '.join(sorted(SQUARE - {'holes'}))}, perhaps holes, and nothing else")
    name = raw["name"]
    if not isinstance(name, str) or not NAME.match(name) or name in seen:
        raise SetupError("each square has a name of its own: small letters, figures and hyphens")
    seen.add(name)
    size, step = _number(raw, "size", 1, 100_000), _number(raw, "relief_step", 0.01, 10_000)
    dot, tile = _number(raw, "picture_step", 0.01, 10_000), _number(raw, "picture_tile", 1, 100_000)
    for whole, part in ((size, step), (size, tile), (tile, dot)):
        if abs(whole / part - round(whole / part)) > 1e-9:
            raise SetupError(f"{name}: {whole} is not a whole number of times {part}")
    if size / step + 1 > MAX_SIDE or size / dot > MAX_SIDE - 1:
        raise SetupError(f"{name}: more than {MAX_SIDE - 1} points on a side")
    return {"name": name, "size": size, "relief_step": step, "picture_step": dot, "picture_tile": tile,
            "holes": raw.get("holes", False)}


def load(root: Path, name: str) -> dict:
    """One map asked for, checked whole; SetupError says what is wrong in it."""
    path = root / OWNER / "maps" / f"{name}.toml"
    if not NAME.match(name) or not path.is_file() or path.stat().st_size > MAX_TOML:
        raise SetupError(f"no map {name} in etl/maps, or it is too large")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise SetupError(f"{name}.toml cannot be read: {e}") from None
    if raw.get("map") != VERSION or raw.get("name") != name:
        raise SetupError(f"{name}.toml must say map = {VERSION} and its own name")
    if unknown := set(raw) - KEYS:
        raise SetupError(f"not known: {', '.join(sorted(unknown))}")
    if raw.get("usage") not in USAGES:
        raise SetupError("usage is open or personal")
    if missing := [k for k in (*SAID, "planet", "relief", "picture") if not str(raw.get(k) or "").strip()]:
        raise SetupError(f"missing: {', '.join(missing)}")
    if type(raw.get("read_on")) is not dt.date:
        raise SetupError("read_on is the day the terms were read")
    if not all(isinstance(raw[k], str) for k in (*SAID, "planet", "relief", "picture")):
        raise SetupError("the source, its terms, the planet and the two addresses are texts: relief, picture")
    address(raw["relief"]), address(raw["picture"])
    _number(raw, "lat", -85, 85)
    _number(raw, "lon", -360, 360)
    _number(raw, "max_mb", 1, 20_000)
    if not isinstance(raw.get("squares"), list) or not raw["squares"]:
        raise SetupError("squares: at least one")
    seen: set[str] = set()
    return {**raw, "read_on": raw["read_on"].isoformat(), "squares": [_square(s, seen) for s in raw["squares"]]}


def names(root: Path) -> list[str]:
    folder = root / OWNER / "maps"
    return sorted(p.stem for p in folder.glob("*.toml")) if folder.is_dir() else []


def _places(t: tiff.Tiff, want: dict, size: float, step: float, points: int,
            first: float) -> tuple[list[float], list[float]]:
    """Columns and rows, in pixels, of a grid of points in metres around the place."""
    col, row = t.pixel(want["lon"], want["lat"])
    wide, high = t.ground(want["lat"])
    ahead = [first + i * step - size / 2 for i in range(points)]
    return [col + a / wide for a in ahead], [row + a / high for a in ahead]


def _measured(t: tiff.Tiff, line: array, holes: bool) -> Iterable[float]:
    """The line, its missing measures as NaN where the square may have some."""
    if not (t.kind == "f" and not all(map(math.isfinite, line)) or t.nodata is not None and t.nodata in line):
        return line
    if not holes:
        raise tiff.TiffError("the piece has a hole: no measure there")
    return [math.nan if v == t.nodata or not math.isfinite(v) else v for v in line]


def relief(t: tiff.Tiff, read: tiff.Read, want: dict, sq: dict) -> array:
    """The heights at the corners of the grid, row by row from the north-west, between the four nearest measures."""
    n = round(sq["size"] / sq["relief_step"]) + 1
    cols, lines = _places(t, want, sq["size"], sq["relief_step"], n, 0.0)
    cols, lines = [c - 0.5 for c in cols], [r - 0.5 for r in lines]  # a measure is at the middle of its pixel
    left, right = math.floor(cols[0]), math.floor(cols[-1]) + 2
    need = sorted({math.floor(r) + d for r in lines for d in (0, 1)})
    got = tiff.rows(t, read, left, right, need)
    got = {r: _measured(t, line, sq["holes"]) for r, line in got.items()}
    across = [(math.floor(c) - left, c - math.floor(c)) for c in cols]
    out = array("f")
    for r in lines:
        up, down, v = got[math.floor(r)], got[math.floor(r) + 1], r - math.floor(r)
        out.extend((up[i] * (1 - u) + up[i + 1] * u) * (1 - v) + (down[i] * (1 - u) + down[i + 1] * u) * v
                   for i, u in across)
    return out


def picture(t: tiff.Tiff, read: tiff.Read, want: dict, sq: dict) -> list[bytes]:
    """The rows of the picture, in grey: each dot is the nearest one of the map. A missing one is black."""
    if t.kind != "B":
        raise tiff.TiffError("the picture is not in 8 bits")
    n, step = round(sq["size"] / sq["picture_step"]), sq["picture_step"]
    cols, lines = _places(t, want, sq["size"], step, n, step / 2)
    left, right = math.floor(cols[0]), math.floor(cols[-1]) + 1
    pick = operator.itemgetter(*(math.floor(c) - left for c in cols)) if n > 1 else lambda line: (line[0],)
    got = tiff.rows(t, read, left, right, [math.floor(r) for r in lines])
    out = []
    for r in lines:
        line = array("B", pick(got[math.floor(r)]))
        _measured(t, line, sq["holes"])
        out.append(line.tobytes())
    return out


def png(lines: list[bytes]) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    head = struct.pack(">IIBBBBB", len(lines[0]), len(lines), 8, 0, 0, 0, 0)
    body = zlib.compress(b"".join(b"\0" + x for x in lines), 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def _write(folder: Path, name: str, body: bytes) -> dict:
    (folder / name).write_bytes(body)
    return {"file": name, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}


def _cut(folder: Path, want: dict, sq: dict, grids: dict) -> dict:
    heights = relief(*grids["relief"], want, sq)
    known = [v for v in heights if v == v]
    if not known:
        raise tiff.TiffError("nothing is measured there")
    low, high = min(known), max(known)
    if sys.byteorder != "little":
        heights.byteswap()
    side = round(sq["size"] / sq["relief_step"]) + 1
    said = {**sq, "relief": {**_write(folder, f"{sq['name']}-relief.f32", heights.tobytes()),
                             "side": side, "low": round(low, 3), "high": round(high, 3),
                             "missing": len(heights) - len(known)}, "pictures": []}
    lines, dots = picture(*grids["picture"], want, sq), round(sq["picture_tile"] / sq["picture_step"])
    for y in range(0, len(lines), dots):
        for x in range(0, len(lines), dots):
            col, row = x // dots, y // dots
            tile = png([line[x:x + dots] for line in lines[y:y + dots]])
            file = _write(folder, f"{sq['name']}-{col}-{row}.png", tile)
            said["pictures"].append({"column": col, "row": row, **file})
    return said


def _swap(new: Path, place: Path) -> None:
    """The new piece takes the former one's place; when that fails, the former one comes back."""
    old = place.with_name(f".{place.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if place.exists():
        os.replace(place, old)
    try:
        os.replace(new, place)
    except OSError:
        if old.exists():
            os.replace(old, place)
        raise
    shutil.rmtree(old, ignore_errors=True)


def _former(place: Path) -> dict:
    """What the piece in place says of itself, when all its files are there."""
    try:
        said = json.loads((place / "carte.json").read_text(encoding="utf-8"))
        files = [f for s in said["squares"] for f in (s["relief"], *s["pictures"])]
        return said if all((place / f["file"]).stat().st_size == f["bytes"] for f in files) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def run(root: Path, name: str, now: dt.datetime, remote: Callable[..., Remote] = Remote) -> dict:
    """Reads one piece, unless neither the maps nor what is asked have changed. A fault leaves the former piece."""
    want = load(root, name)
    place = root / OWNER / "shared" / want["usage"] / TOPIC / name
    new, former, budget = place.with_name(f".{name}.{os.getpid()}.new"), _former(place), int(want["max_mb"] * 1e6)
    links: dict[str, Remote] = {}
    try:
        grids, files = {}, {}
        for what in ("relief", "picture"):
            links[what] = link = remote(want[what], budget)
            grids[what] = (tiff.load(link.read), link.read)
            files[what] = {"url": want[what], "edition": link.mark, "bytes": link.size}
        same = former.get("asked") == want and former.get("files") == files
        if same and all(f["edition"] for f in files.values()) and former.get("by") == __version__:
            return {"map": name, "new": False, "folder": str(place), "collected_at": former["collected_at"]}
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(parents=True)
        squares = [_cut(new, want, sq, grids) for sq in want["squares"]]
        write_json(new / "carte.json", {"v": VERSION, "by": __version__, "asked": want, "files": files,
                                        "collected_at": stamp(now), "radius": grids["relief"][0].radius,
                                        "squares": squares})
        _swap(new, place)
    except (FetchError, tiff.TiffError, SetupError, struct.error, zlib.error, OSError) as e:
        why = str(e) if isinstance(e, FetchError | tiff.TiffError | SetupError) else type(e).__name__
        return {"map": name, "new": False, "fault": why, **({"kept": former["collected_at"]} if former else {})}
    finally:
        for link in links.values():
            link.close()
        shutil.rmtree(new, ignore_errors=True)
    read = sum(budget - link.left for link in links.values())
    return {"map": name, "new": True, "folder": str(place), "read_mb": round(read / 1e6, 1),
            "relief": [{k: s[k] if k == "name" else s["relief"][k] for k in ("name", "low", "high")} for s in squares]}
