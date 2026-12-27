"""Files through an engine, on an invented engine: no test reaches the network."""

import datetime as dt
import hashlib
import io
import json
import urllib.error

import pytest

from aqueduc import cli, files, torrent
from aqueduc.engine import EngineDown, EngineError, QBittorrent
from aqueduc.feed import SetupError

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
KEY = "qbt_s3cret"
DATA = b"a file " * 1000
SHA = hashlib.sha256(DATA).hexdigest()
ID = "e" * 40


def code(v):
    if isinstance(v, int):
        return b"i%de" % v
    if isinstance(v, bytes):
        return b"%d:%s" % (len(v), v)
    if isinstance(v, list):
        return b"l" + b"".join(map(code, v)) + b"e"
    return b"d" + b"".join(code(k) + code(v[k]) for k in sorted(v)) + b"e"


def seed(name=b"image.iso", size=7000, **info):
    return code({b"announce": b"http://tracker.invalid", b"info": {
        b"length": size, b"name": name, b"piece length": 16384, b"pieces": b"x" * 20,
        **{k.replace("_", " ").encode(): v for k, v in info.items()}}})


class Engine:
    """What an engine holds, and what it is asked."""

    def __init__(self):
        self.held, self.added, self.down = {}, [], False

    def _up(self):
        if self.down:
            raise EngineDown("ConnectionRefusedError")

    def find(self, hashes):
        self._up()
        return next((i for i, t in self.held.items() if t["v1"] in hashes), None)

    def add(self, raw, ratio):
        self._up()
        v1 = torrent.parse(raw).hashes[0]
        self.added.append((v1, ratio))
        self.held[ID + v1[:4]] = {"v1": v1, "progress": 0}
        return ID + v1[:4]

    def state(self, id):
        self._up()
        return self.held.get(id)

    def done(self):
        for t in self.held.values():
            t["progress"] = 1


@pytest.fixture
def box(tmp_path):
    (tmp_path / "hub").mkdir()
    (tmp_path / "in").mkdir()
    return tmp_path / "hub", tmp_path / "in", Engine()


def ask(root, raw=None, sha256=SHA, usage="open", source="https://example.org", licence="CC0-1.0"):
    return files.ask(root, raw or seed(), sha256=sha256, usage=usage, source=source, licence=licence, now=NOW)


def step(box, limit=10**9):
    root, inbox, engine = box
    return files.fetch(root, inbox, engine, limit, NOW)


@pytest.mark.parametrize("usage", ["open", "personal"])
def test_a_file_asked_for_is_filed_under_its_sha256_on_its_side(box, usage):
    root, inbox, engine = box
    ask(root, usage=usage)
    assert step(box)[SHA]["state"] == "fetching" and engine.added[0][1] == 1
    assert step(box)[SHA]["state"] == "fetching"
    (inbox / "image.iso").write_bytes(DATA)
    engine.done()
    q = step(box)[SHA]
    assert (q["state"], q["place"]) == ("filed", f"{usage}/{SHA}")
    assert (root / "etl/files" / q["place"]).read_bytes() == DATA and (inbox / "image.iso").exists()
    assert not list((root / "etl/files").glob("*.part"))
    engine.down = True
    assert "fault" not in step(box)[SHA] and len(engine.added) == 1


def test_a_file_that_is_not_the_publisher_s_goes_to_quarantine(box):
    root, inbox, engine = box
    ask(root)
    step(box)
    (inbox / "image.iso").write_bytes(b"other")
    engine.done()
    q = step(box)[SHA]
    assert q["state"] == "quarantined" and q["place"].startswith("quarantine/") and "SHA-256" in q["why"]
    assert not (root / "etl/files/open").exists()


def test_an_engine_that_is_down_leaves_the_request_and_says_so(box):
    root, _, engine = box
    ask(root)
    engine.down = True
    q = step(box)[SHA]
    assert q["state"] == "requested" and q["fault"] == "ConnectionRefusedError"
    engine.down = False
    assert "fault" not in step(box)[SHA]


def test_what_the_engine_already_holds_is_not_added_twice_and_what_it_lost_is_asked_again(box):
    root, _, engine = box
    ask(root)
    engine.add(seed(), 1)
    step(box)
    assert len(engine.added) == 1
    engine.held.clear()
    assert step(box)[SHA]["state"] == "requested"
    assert step(box)[SHA]["state"] == "fetching" and len(engine.added) == 2


def test_a_file_over_the_limit_waits_and_stops_no_other(box):
    root, _, engine = box
    ask(root, seed(b"large", 900), "a" * 64)
    ask(root, seed(b"small", 90), "b" * 64)
    got = step(box, limit=100)
    assert got["a" * 64]["fault"] == "no room left under the limit set" and got["b" * 64]["state"] == "fetching"
    ask(root, seed(b"third", 20), "c" * 64)
    assert "fault" in step(box, limit=100)["c" * 64] and len(engine.added) == 1


def test_a_link_out_of_the_engine_s_folder_is_not_followed(box):
    root, inbox, engine = box
    (root / "private").write_bytes(DATA)
    try:
        (inbox / "image.iso").symlink_to(root / "private")
    except OSError:
        pytest.skip("no links here")
    ask(root)
    step(box)
    engine.done()
    assert step(box)[SHA]["fault"] == "the file is not in the engine's folder"


@pytest.mark.parametrize("bad", [{"sha256": "short"}, {"usage": "none"}, {"source": " "}, {"licence": ""}])
def test_a_request_without_its_sheet_is_refused(box, bad):
    with pytest.raises(SetupError):
        ask(box[0], **bad)
    assert files.load(box[0]) == {}


def test_a_request_is_kept_once_and_a_list_that_cannot_be_read_is_left_alone(box):
    ask(box[0])
    with pytest.raises(SetupError, match="already asked for"):
        ask(box[0])
    path = box[0] / "etl/files/requests.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(SetupError, match="left as it is"):
        step(box)
    assert path.read_text(encoding="utf-8") == "{"


def test_a_torrent_says_its_file_and_its_hashes():
    one = torrent.parse(seed())
    assert (one.name, one.size, [len(h) for h in one.hashes]) == ("image.iso", len(DATA), [40])
    assert [len(h) for h in torrent.parse(seed(meta_version=2)).hashes] == [40, 64]
    second = code({b"info": {b"meta version": 2, b"name": b"n", b"file tree": {b"n": {b"": {b"length": 5}}}}})
    assert torrent.parse(second).size == 5 and len(torrent.parse(second).hashes[0]) == 64


@pytest.mark.parametrize("raw", [
    b"", b"<html>", b"d4:infoi1ee", b"99999999999:x", b"l" * 5000, seed(b"../out"), seed(b".."), seed(size=0),
    seed(size=-1),     code({b"info": {b"name": b"n", b"length": 5}}),
    code({b"info": {b"name": b"n", b"files": [], b"pieces": b""}}), b"x" * (torrent.MAX_BYTES + 1)])
def test_what_is_not_a_torrent_of_one_file_is_refused(raw):
    with pytest.raises(torrent.TorrentError):
        torrent.parse(raw)


class Api:
    """qBittorrent's answers by a piece of the address; what was sent is kept."""

    def __init__(self, **said):
        self.said, self.sent = said, []

    def __call__(self, req):
        self.sent.append(req)
        said = next(v for k, v in self.said.items() if k in req.full_url)
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, bytes) else json.dumps(said).encode()


def test_qbittorrent_is_asked_in_its_own_words():
    held = [{"hash": ID, "infohash_v1": "1" * 40, "infohash_v2": "2" * 64, "progress": 0.5}, "odd"]
    api = Api(info=held, add={"added_torrent_ids": [ID]}, stop=b"", start=b"", delete=b"")
    qb = QBittorrent("http://127.0.0.1:8080/", KEY, send=api)
    assert qb.add(b"SEED", 1.0) == ID
    sent = api.sent[0]
    assert b"SEED" in sent.data and b"aqueduc" in sent.data and sent.get_header("Authorization") == f"Bearer {KEY}"
    assert qb.find(["1" * 40]) == qb.find(["2" * 64]) == ID and qb.find(["3" * 40]) is None
    assert "category=aqueduc" in api.sent[1].full_url and qb.state(ID)["progress"] == 0.5
    qb.pause(ID), qb.resume(ID), qb.remove(ID)
    assert [r.full_url.rsplit("/", 1)[1] for r in api.sent[-3:]] == ["stop", "start", "delete"]
    assert b"deleteFiles=false" in api.sent[-1].data


def test_an_engine_s_fault_never_holds_the_key():
    no = urllib.error.HTTPError(f"http://x/{KEY}", 403, KEY, {}, io.BytesIO())
    for said, kind in ((no, EngineError), (urllib.error.URLError(OSError(KEY)), EngineDown), (b"Ok.", EngineError)):
        with pytest.raises(kind) as e:
            QBittorrent("https://box.example", KEY, send=Api(torrents=said)).find(["x"])
        assert KEY not in str(e.value)
    with pytest.raises(EngineError, match="5.2 or later"):
        QBittorrent("http://10.0.0.2:1", KEY, send=Api(add=b"Ok.")).add(b"", 1)


@pytest.mark.parametrize("address", ["", "http://example.org", "http://8.8.8.8", "ftp://127.0.0.1", "http://a@127.0.0.1"])
def test_the_key_goes_to_a_private_address_or_over_https(address):
    with pytest.raises(SetupError):
        QBittorrent(address, KEY)
    for good in ("http://localhost:8080", "http://100.64.0.3:8080", "http://[::1]:8080", "https://example.org"):
        QBittorrent(good, KEY)
    with pytest.raises(SetupError):
        QBittorrent("https://example.org", " ")


def test_the_command_asks_fetches_and_lists(box, monkeypatch, capsys, tmp_path):
    root, inbox, engine = box
    (tmp_path / "a.torrent").write_bytes(seed())
    monkeypatch.setenv("HUB_DATA", str(root))
    monkeypatch.setattr(cli, "QBittorrent", lambda address, key: engine)
    order = ["ask", str(tmp_path / "a.torrent"), "--sha256", SHA, "--usage", "open", "--source", "s", "--licence", "l"]
    assert cli.main(order) == 0 and cli.main(order) == 2
    monkeypatch.delenv("AQUEDUC_FILES_MAX_GB", raising=False)
    assert cli.main(["fetch"]) == 2 and engine.added == []
    monkeypatch.setenv("AQUEDUC_FILES_MAX_GB", "1")
    assert cli.main(["fetch"]) == 2  # the engine's folder is not set
    monkeypatch.setenv("AQUEDUC_QBT_FOLDER", str(inbox))
    assert cli.main(["fetch"]) == 0
    engine.down = True
    assert cli.main(["fetch"]) == 1
    capsys.readouterr()
    assert cli.main(["files"]) == 0 and json.loads(capsys.readouterr().out)[SHA]["state"] == "fetching"
    assert cli.main(["ask", str(tmp_path / "none"), *order[2:]]) == 2
