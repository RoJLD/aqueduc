"""Files: what was asked for, kept between runs; each run hands over, looks, checks and files, and never waits.

``<HUB_DATA>/etl/files/``: ``requests.json`` and the .torrent files, ``open/`` and ``personal/`` (each file under its
SHA-256), ``quarantine/``. States: requested, fetching, filed, quarantined. Nothing is opened, run or deleted.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

from . import torrent
from .engine import EngineError
from .feed import OWNER, USAGES, SetupError, stamp, write_json

VERSION = 1
SHA = re.compile(r"^[0-9a-f]{64}$")
RATIO = 1.0
BLOCK = 1024 * 1024
WAITING = ("requested", "fetching")


def _folder(root: Path) -> Path:
    return root / OWNER / "files"


def load(root: Path) -> dict[str, dict]:
    path = _folder(root) / "requests.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["v"] == VERSION and all(isinstance(q, dict) for q in raw["requests"].values()):
            return raw["requests"]
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    raise SetupError("etl/files/requests.json cannot be read: it is left as it is")


def _save(root: Path, requests: dict[str, dict]) -> None:
    write_json(_folder(root) / "requests.json", {"v": VERSION, "requests": requests})


def ask(root: Path, raw: bytes, *, sha256: str, usage: str, source: str, licence: str, now: dt.datetime) -> str:
    """Keeps one request; its id is the SHA-256 the publisher gives."""
    want = sha256.strip().lower()
    if not SHA.match(want):
        raise SetupError("the publisher's SHA-256 is needed: 64 hexadecimal figures")
    if usage not in USAGES:
        raise SetupError("the right of use is open or personal; without a right to copy, a file is not asked for")
    if not source.strip() or not licence.strip():
        raise SetupError("the source and its licence are needed")
    what = torrent.parse(raw)
    requests = load(root)
    if want in requests:
        raise SetupError(f"already asked for: {requests[want].get('state')}")
    seed = _folder(root) / "torrents" / f"{want}.torrent"
    seed.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(seed, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(raw)
    requests[want] = {"state": "requested", "name": what.name, "size": what.size, "hashes": list(what.hashes),
                      "usage": usage, "source": source.strip(), "licence": licence.strip(), "asked_at": stamp(now)}
    _save(root, requests)
    return want


def _copy(src: Path, part: Path) -> str:
    """Copied in blocks, never held whole; the SHA-256 is of what was written."""
    seen = hashlib.sha256()
    with src.open("rb") as r, open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as w:
        while block := r.read(BLOCK):
            seen.update(block)
            w.write(block)
    return seen.hexdigest()


def _file(root: Path, inbox: Path, want: str, q: dict, now: dt.datetime) -> None:
    src = (inbox / q["name"]).resolve()
    if src.parent != inbox.resolve() or not src.is_file():
        raise EngineError("the file is not in the engine's folder")
    part = _folder(root) / f"{want}.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    try:
        got = _copy(src, part)
        side = q["usage"] if got == want else "quarantine"
        dest = _folder(root) / side / got
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    q.update(state="filed" if got == want else "quarantined", place=f"{side}/{got}", checked_at=stamp(now))
    if got != want:
        q["why"] = "its SHA-256 is not the publisher's"


def _step(root: Path, inbox: Path, engine, want: str, q: dict, room: int, now: dt.datetime) -> None:
    if q["state"] == "requested":
        known = engine.find(q["hashes"])
        if known is None:
            if q["size"] > room:
                raise EngineError("no room left under the limit set")
            known = engine.add((_folder(root) / "torrents" / f"{want}.torrent").read_bytes(), RATIO)
        q.update(state="fetching", engine_id=known)
        return
    now_there = engine.state(q["engine_id"])
    if now_there is None:
        q["state"] = "requested"  # taken out of the engine by hand: asked again at the next run
        return
    q["progress"] = float(now_there.get("progress") or 0)
    if q["progress"] >= 1:
        _file(root, inbox, want, q, now)


def fetch(root: Path, inbox: Path, engine, limit: int, now: dt.datetime) -> dict:
    """One run over what is asked for. A fault stays with its request, and stops no other."""
    if not inbox.is_absolute() or not inbox.is_dir():
        raise SetupError("the engine's folder must be the full path of a folder that exists")
    requests = load(root)
    for want, q in requests.items():
        if q["state"] not in WAITING:
            continue
        held = sum(o["size"] for o in requests.values() if o["state"] != "requested")
        q.pop("fault", None)
        try:
            _step(root, inbox, engine, want, q, limit - held, now)
        except (EngineError, OSError) as e:
            q["fault"] = str(e) if isinstance(e, EngineError) else f"disk: {type(e).__name__}"
        _save(root, requests)
    return requests
