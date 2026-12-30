"""Pieces of planets, cut out of invented maps served by an invented host: no test reaches the network."""

import datetime as dt
import http.client
import json
import math
import struct
import zlib
from array import array

import pytest

from aqueduc import cli, daily, feed, fiche, maps, tiff
from aqueduc.raw import FetchError

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
R = 1000.0  # a planet of one kilometre: 17.45 m a degree
LAT = 60.0  # there, a pixel is half as wide on the ground as on the grid
CORNER = (0.0, 1100.0)


def tif(value, width=200, height=160, scale=1.0, kind="f", *, rows=1, tile=0, pack=False, big=False, order="<",
        nodata=None, predictor=1, drop=(), point=False, more=None):
    """A GeoTIFF whose pixel (column, row) is value(column, row)."""
    pixels = [[value(c, r) for c in range(width)] for r in range(height)]
    if tile:
        blocks = [[[pixels[r][c] if r < height and c < width else 0 for c in range(x, x + tile)]
                   for r in range(y, y + tile)]
                  for y in range(0, height, tile) for x in range(0, width, tile)]
    else:
        blocks = [pixels[y:y + rows] for y in range(0, height, rows)]
    raw = []
    for b in blocks:
        if predictor == 2:
            b = [[(v - (line[i - 1] if i else 0)) & 255 for i, v in enumerate(line)] for line in b]
        body = b"".join(struct.pack(f"{order}{len(line)}{kind}", *line) for line in b)
        raw.append(zlib.compress(body) if pack else body)
    tags = {256: ("I", [width]), 257: ("I", [height]), 258: ("H", [struct.calcsize(kind) * 8]),
            259: ("H", [8 if pack else 1]), 277: ("H", [1]), 317: ("H", [predictor]),
            339: ("H", [3 if kind == "f" else 1]), 33550: ("d", [scale, scale, 0.0]),
            33922: ("d", [0, 0, 0, *CORNER, 0]), 34736: ("d", [R, 0.0]),
            34735: ("H", [1, 1, 0, 4 + point, 1024, 0, 1, 1, 2057, 34736, 1, 0, 3075, 0, 1, 17, 3078, 34736, 1, 1,
                          *([1025, 0, 1, 2] if point else [])]), **(more or {})}
    if nodata is not None:
        tags[42113] = ("s", (str(nodata) + "\0").encode())
    tags |= {322: ("I", [tile]), 323: ("I", [tile])} if tile else {278: ("I", [rows])}
    where = 324 if tile else 273
    counts = 325 if tile else 279
    tags[counts] = ("I", [len(b) for b in raw])
    tags[where] = ("Q" if big else "I", [0] * len(raw))
    tags = {k: v for k, v in sorted(tags.items()) if k not in drop}
    code = {"H": 3, "I": 4, "Q": 16, "d": 12, "s": 2}
    entry, first, word, room = (20, 8, "Q", 8) if big else (12, 2, "I", 4)
    start = 16 if big else 8

    def lay(offsets):
        at, table, data = start + first + entry * len(tags) + room, b"", b""
        for k, (c, v) in tags.items():
            v = offsets if k == where else v
            body = v if c == "s" else struct.pack(f"{order}{len(v)}{c}", *v)
            table += struct.pack(f"{order}HH{word}", k, code[c], len(v))
            if len(body) <= room:
                table += body.ljust(room, b"\0")
            else:
                table += struct.pack(order + word, at + len(data))
                data += body
        return struct.pack(order + ("Q" if big else "H"), len(tags)) + table + b"\0" * room + data
    base, offsets = start + len(lay([0] * len(raw))), []
    for b in raw:
        offsets.append(base)
        base += len(b)
    mark = b"II" if order == "<" else b"MM"
    head = mark + (struct.pack(order + "HHHQ", 43, 8, 0, 16) if big else struct.pack(order + "HI", 42, 8))
    return head + lay(offsets) + b"".join(raw)


def of(body):
    return lambda parts: (body[a:a + n] for a, n in parts)


class Link:
    def __init__(self, host):
        self.host = host

    def request(self, method, path, headers):
        self.host.asked.append((path, headers["Range"]))
        self.now = path.strip("/").split(".")[0], headers["Range"]

    def getresponse(self):
        wrong = self.host.trouble.pop(0) if self.host.trouble else None
        if isinstance(wrong, Exception):
            raise wrong
        name, span = self.now
        a, b = map(int, span.removeprefix("bytes=").split("-"))
        body = self.host.files.get(name, b"-")
        said = {"ETag": self.host.tag, "Content-Range": f"bytes {a}-{min(b, len(body) - 1)}/{len(body)}"}
        part = body[a:b + 1]
        if isinstance(wrong, dict):
            said |= wrong
            part = b"" if "Location" in wrong else part
        if wrong == "short":
            part = part[:-1]
        answer = type("Answer", (), {})()
        answer.status = wrong if isinstance(wrong, int) else 302 if "Location" in said else 206
        answer.getheader, answer.read = said.get, lambda n: part[:n]
        return answer

    def close(self):
        pass


class Host:
    """Serves files by ranges over an invented connection; ``trouble`` is raised or answered first, one a request."""

    def __init__(self, **files):
        self.files, self.asked, self.trouble, self.tag, self.opened = files, [], [], '"one"', 0

    def __call__(self, host):
        self.opened += 1
        return Link(self)

    def remote(self, url, most):
        return maps.Remote(url, most, self, lambda s: None)


def middle(col, row):
    """The place at the corner of a pixel of the maps of ``tif``, one metre a pixel."""
    return {"lon": math.degrees((CORNER[0] + col) / R), "lat": math.degrees((CORNER[1] - row) / R)}


def slope(c, r):
    return 2.0 * c - 3.0 * r


def ask(root, body=None, **over):
    top = {"map": 1, "name": "hill", "planet": "mars", "usage": "open", "source": "Example", "licence": "free",
           "proof": "https://maps.example/terms", "credit": "Example", "max_mb": 5, **middle(100, 80),
           "relief": "https://maps.example/relief.tif", "picture": "https://maps.example/picture.tif", **over}
    square = {"name": "near", "size": 16, "relief_step": 1, "picture_step": 0.5, "picture_tile": 8}
    text = "\n".join(f"{k} = {json.dumps(v)}" for k, v in top.items() if v is not None) + "\nread_on = 2026-12-01\n"
    text += "[[squares]]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in {**square, **(body or {})}.items())
    path = root / "etl/maps/hill.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def host(**more):
    return Host(relief=tif(slope, **more), picture=tif(lambda c, r: (c + 2 * r) % 251 + 1, kind="B"))


@pytest.mark.parametrize("more", [{}, {"rows": 7}, {"tile": 16}, {"tile": 16, "pack": True}, {"big": True},
                                  {"order": ">"}, {"rows": 1000}])
def test_a_window_is_the_same_whatever_the_file(more):
    body = tif(slope, **more)
    t = tiff.load(of(body))
    got = tiff.rows(t, of(body), 10, 60, [0, 31, 159])
    assert {r: list(v) for r, v in got.items()} == {r: [slope(c, r) for c in range(10, 60)] for r in (0, 31, 159)}


def test_a_picture_packed_by_differences():
    body = tif(lambda c, r: (7 * c + r) % 256, kind="B", pack=True, predictor=2, rows=4)
    assert list(tiff.rows(tiff.load(of(body)), of(body), 3, 90, [9])[9]) == [(7 * c + 9) % 256 for c in range(3, 90)]


def test_the_place_of_a_pixel_and_what_it_covers():
    t = tiff.load(of(tif(slope)))
    at = middle(100, 80)
    assert t.pixel(at["lon"], at["lat"]) == pytest.approx((100, 80))
    assert t.ground(LAT) == pytest.approx((0.5, 1.0))
    assert tiff.load(of(tif(slope, point=True))).pixel(at["lon"], at["lat"]) == pytest.approx((100.5, 80.5))


@pytest.mark.parametrize(("body", "why"), [
    (b"nothing" * 20, "not a TIFF"), (b"II" + struct.pack("<HI", 41, 8) + b"\0" * 90, "not a TIFF"),
    (tif(slope, drop=(33550,)), "not placed"), (tif(slope, drop=(34735,)), "equirectangular"),
    (tif(slope, drop=(257,)), "tag 257"), (tif(slope, more={259: ("H", [5])}), "compression 5"),
    (tif(slope, predictor=3), "predictor 3"), (tif(slope, more={277: ("H", [3])}), "one band"),
    (tif(slope, more={279: ("I", [1])}, drop=(273,)), "blocks")])
def test_a_file_that_cannot_be_used_says_why(body, why):
    with pytest.raises(tiff.TiffError, match=why):
        tiff.load(of(body))


def test_a_window_out_of_the_map_or_cut_short():
    body = tif(slope)
    t = tiff.load(of(body))
    with pytest.raises(tiff.TiffError, match="leaves the map"):
        tiff.rows(t, of(body), -1, 5, [0])
    with pytest.raises(tiff.TiffError, match="cut short"):
        tiff.rows(t, of(body[:-10]), 0, 200, [159])


def test_the_relief_is_true_to_the_ground(tmp_path):
    """A slope read between its measures stays the slope, in metres on the ground and not on the grid."""
    ask(tmp_path)
    served = host()
    said = maps.run(tmp_path, "hill", NOW, served.remote)
    assert said["new"], said
    place = tmp_path / "etl/shared/open/cartes/hill"
    card = json.loads((place / "carte.json").read_text(encoding="utf-8"))
    near = card["squares"][0]
    got = array("f", (place / near["relief"]["file"]).read_bytes())
    wide = math.cos(math.radians(middle(100, 80)["lat"]))
    assert near["relief"]["side"] == 17 and len(got) == 17 * 17
    for x, y in ((0, 0), (16, 0), (8, 8), (3, 13)):
        assert got[y * 17 + x] == pytest.approx(slope(99.5 + (x - 8) / wide, 79.5 + y - 8), abs=1e-3)
    assert [(p["column"], p["row"]) for p in near["pictures"]] == [(0, 0), (1, 0), (0, 1), (1, 1)]
    png = (place / near["pictures"][3]["file"]).read_bytes()
    assert struct.unpack(">II", png[16:24]) == (16, 16)
    size = struct.unpack(">I", png[33:37])[0]
    dots = zlib.decompress(png[41:41 + size])
    assert dots[1] == (math.floor(100 + 0.25 / wide) + 2 * 80) % 251 + 1
    assert card["asked"]["credit"] == "Example" and card["files"]["relief"]["edition"] == '"one"'
    assert not list(place.parent.glob(".*"))


def test_only_the_parts_touched_are_read_and_once(tmp_path):
    ask(tmp_path)
    served = host()
    maps.run(tmp_path, "hill", NOW, served.remote)
    assert served.opened <= 2 * maps.AT_ONCE
    before = len(served.asked)
    again = maps.run(tmp_path, "hill", NOW + dt.timedelta(days=1), served.remote)
    assert not again["new"] and again["collected_at"] == feed.stamp(NOW)
    assert len(served.asked) - before == 2  # the head of each file, and nothing of the piece
    served.tag = '"two"'
    assert maps.run(tmp_path, "hill", NOW, served.remote)["new"]
    next((tmp_path / "etl/shared/open/cartes/hill").glob("*.f32")).unlink()
    assert maps.run(tmp_path, "hill", NOW, served.remote)["new"]


def test_parts_that_follow_are_one_request_and_far_ones_are_not():
    served = Host(relief=bytes(range(256)) * 1000)
    link = served.remote("https://maps.example/relief.tif", 10**6)
    assert list(link.read([(0, 2), (4, 2), (200_000, 1)])) == [b"\0\1", b"\4\5", bytes([200_000 % 256])]
    assert sorted(r for _, r in served.asked) == ["bytes=0-5", "bytes=200000-200000"]


@pytest.mark.parametrize("trouble", [ConnectionResetError(), "short", 503, http.client.BadStatusLine("x")])
def test_a_part_that_stops_is_asked_for_again(trouble):
    served = Host(relief=b"abcdef")
    served.trouble = [trouble]
    assert served.remote("https://maps.example/relief.tif", 100).part(1, 3) == b"bcd"
    assert len(served.asked) == 2


@pytest.mark.parametrize(("trouble", "why"), [
    ([200], "HTTP 200"), ([404], "HTTP 404"), ([{"Content-Range": "bytes 9-10/11"}], "not the part"),
    ([{}, {"ETag": '"new"'}], "changed while"), ([OSError()] * 9, "OSError")])
def test_a_host_that_does_not_do_as_asked(trouble, why):
    served = Host(relief=b"abcdef")
    served.trouble = trouble
    link = served.remote("https://maps.example/relief.tif", 100)
    with pytest.raises(FetchError, match=why):
        for _ in range(2):
            link.part(0, 3)


def test_a_fault_leaves_the_former_piece(tmp_path):
    ask(tmp_path)
    served = host()
    maps.run(tmp_path, "hill", NOW, served.remote)
    place = tmp_path / "etl/shared/open/cartes/hill"
    before = {p.name: p.read_bytes() for p in place.iterdir()}
    served.tag = '"two"'
    served.files["relief"] = tif(lambda c, r: -9999.0 if (c, r) == (100, 80) else 1.0, nodata=-9999)
    said = maps.run(tmp_path, "hill", NOW, served.remote)
    assert "hole" in said["fault"] and said["kept"] == feed.stamp(NOW)
    served.files["relief"] = tif(lambda c, r: math.nan)
    assert "hole" in maps.run(tmp_path, "hill", NOW, served.remote)["fault"]
    ask(tmp_path, max_mb=1, body={"size": 512, "picture_tile": 512})
    assert "leaves the map" in maps.run(tmp_path, "hill", NOW, served.remote)["fault"]
    assert {p.name: p.read_bytes() for p in place.iterdir()} == before and not list(place.parent.glob(".*"))


def test_a_square_may_say_that_it_has_holes(tmp_path):
    ask(tmp_path, body={"holes": True})
    served = host()
    served.files["relief"] = tif(lambda c, r: -9999.0 if c < 100 else 1.0, nodata=-9999)
    said = maps.run(tmp_path, "hill", NOW, served.remote)
    card = json.loads((tmp_path / "etl/shared/open/cartes/hill/carte.json").read_text(encoding="utf-8"))
    one = card["squares"][0]["relief"]
    assert said["new"] and one["low"] == one["high"] == 1 and one["missing"] == 9 * 17
    served.files["relief"] = tif(lambda c, r: -9999.0, nodata=-9999)
    served.tag = '"two"'
    assert "nothing" in maps.run(tmp_path, "hill", NOW, served.remote)["fault"]


def test_never_more_than_the_room_given():
    with pytest.raises(FetchError, match="max_mb"):
        Host(relief=b"abc").remote("https://maps.example/relief.tif", 2).read([(0, 3)]).__next__()


@pytest.mark.parametrize(("over", "why"), [
    ({"map": 2}, "map = 1"), ({"usage": "all"}, "usage"), ({"credit": " "}, "credit"), ({"lat": 89}, "lat"),
    ({"lon": True}, "lon"), ({"colour": 1}, "colour"), ({"max_mb": None}, "max_mb"), ({"relief": 3}, "relief"),
    ({"relief": "http://maps.example/a.tif"}, "https"), ({"picture": "https://maps.example/a.tif?key=1"}, "https"),
    ({"body": {"size": 15}}, "whole number"), ({"body": {"name": "../x"}}, "name"),
    ({"body": {"more": 1}}, "nothing else"),
    ({"body": {"size": 10_000, "relief_step": 1, "picture_tile": 10_000}}, "points on a side")])
def test_a_map_wrongly_asked_for(tmp_path, over, why):
    ask(tmp_path, **over)
    with pytest.raises(feed.SetupError, match=why):
        maps.run(tmp_path, "hill", NOW, host().remote)


def test_the_example_can_be_asked_for(tmp_path, monkeypatch, capsys):
    (tmp_path / "etl/maps").mkdir(parents=True)
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["maps"]) == 2
    with open("examples/maps/jezero.toml", encoding="utf-8") as f:
        (tmp_path / "etl/maps/jezero.toml").write_text(f.read(), encoding="utf-8")
    assert maps.names(tmp_path) == ["jezero"] and maps.load(tmp_path, "jezero")["planet"] == "mars"
    monkeypatch.setattr(maps, "run", lambda root, name, now: {"map": name, "fault": "down"})
    assert cli.main(["maps"]) == 1 and "down" in capsys.readouterr().out
    assert cli.main(["maps", "../x"]) == 1
    with pytest.raises(feed.SetupError):
        maps.load(tmp_path, "../x")


def test_a_connection_goes_through_the_proxy_of_the_computer(monkeypatch):
    monkeypatch.setattr(maps.urllib.request, "proxy_bypass", lambda host: host == "near.example")
    monkeypatch.setattr(maps.urllib.request, "getproxies", lambda: {"https": "http://me:a%40b@proxy.example:3128"})
    link = maps._connect("maps.example")
    assert (link.host, link.port, link._tunnel_host) == ("proxy.example", 3128, "maps.example")
    assert link._tunnel_headers["Proxy-Authorization"] == "Basic bWU6YUBi"
    assert maps._connect("near.example").host == "near.example"


def test_a_file_kept_elsewhere_is_read_there_and_never_without_https():
    served = Host(relief=b"abcdef")
    served.trouble = [{"Location": "https://store.example/relief.tif"}]
    link = served.remote("https://maps.example/old.tif", 100)
    assert link.part(0, 2) == b"ab" and link.part(2, 2) == b"cd"
    assert link.host == "store.example" and [p for p, _ in served.asked] == ["/old.tif", "/relief.tif", "/relief.tif"]
    served.trouble = [{"Location": "http://store.example/relief.tif"}]
    with pytest.raises(feed.SetupError, match="https"):
        link.part(0, 2)
    served.trouble = [{"Location": "/relief.tif"}] * 9
    with pytest.raises(FetchError, match="HTTP 302"):
        served.remote("https://maps.example/old.tif", 100).part(0, 2)


def test_many_parts_come_back_in_order_and_a_fault_stops_them():
    served = Host(relief=bytes(range(200)) * 50_000)
    link = served.remote("https://maps.example/relief.tif", 10**6)
    parts = [(i * 100_000 + i, 1) for i in range(90)]
    assert list(link.read(parts)) == [bytes([i]) for i in range(90)]
    served.trouble = [404] * 90
    with pytest.raises(FetchError, match="404"):
        list(link.read(parts))


# The maps of a fiche, read by its daily pass.

def passing(root, monkeypatch, served, usage="company", names=("hill",)):
    real = maps.run
    monkeypatch.setattr(maps, "run", lambda *a: real(*a, remote=served))
    f = fiche.parse(f'fiche = 1\nname = "pond"\nusage = "{usage}"\nmaps = {json.dumps(list(names))}\n')
    return fiche.run(f, root, None, NOW, {})


def test_a_fiche_cuts_its_maps_and_a_fault_leaves_the_others(tmp_path, monkeypatch):
    ask(tmp_path)
    said, good = passing(tmp_path, monkeypatch, host().remote, names=("absent", "hill"))
    assert not good and "no map absent" in said["maps"]["absent"]["fault"] and said["maps"]["hill"]["new"]
    assert (tmp_path / "etl/shared/open/cartes/hill/carte.json").is_file()
    assert list(daily._faults(said["maps"])) == ["absent"]


def test_a_good_pass_over_a_map(tmp_path, monkeypatch):
    ask(tmp_path)
    assert passing(tmp_path, monkeypatch, host().remote)[1]


def test_a_company_never_reads_a_personal_map(tmp_path, monkeypatch):
    ask(tmp_path, usage="personal")
    served = host()
    said, good = passing(tmp_path, monkeypatch, served.remote)
    assert not good and "personal use alone" in said["maps"]["hill"]["fault"] and not served.asked


def test_a_preview_shows_the_maps_and_writes_nothing(tmp_path):
    ask(tmp_path)
    f = fiche.parse('fiche = 1\nname = "pond"\nusage = "company"\nmaps = ["hill", "absent"]\n')
    seen = fiche.preview(f, tmp_path, {})["maps"]
    assert seen["hill"]["max_mb"] == 5 and "fault" in seen["absent"] and not (tmp_path / "etl/shared").exists()


def test_a_wrong_name_of_map_is_refused():
    with pytest.raises(feed.SetupError, match="maps: '../x' is not the name"):
        fiche.parse('fiche = 1\nname = "pond"\nusage = "personal"\nmaps = ["../x"]\n')
