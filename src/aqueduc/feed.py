"""The common folder: what the apps want, and the feeds written for them (the hub kit's feed format 1).

``<HUB_DATA>/<app>/shared/wants/<topic>.json`` is read; ``<HUB_DATA>/etl/shared/<open|personal>/<topic>.json`` is
written, whole, each run. ``etl`` is this program's role: its name never enters the format.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

ENV = "HUB_DATA"
OWNER = "etl"
VERSION = 1
USAGES = ("open", "personal")
MAX_WANTS_BYTES = 1024 * 1024
REF = re.compile(r"^[a-z0-9-]{1,32}:[A-Za-z0-9./^_=-]{1,64}$")


class SetupError(ValueError):
    """What the person has to set right before a run."""


def common_root(raw: str | None, name: str = ENV) -> Path:
    if not (raw or "").strip():
        raise SetupError(f"{name} is not set: it names the common folder, a full path")
    root = Path(raw.strip())
    if not root.is_absolute():
        raise SetupError(f"{name} must be a full path")
    if not root.is_dir():
        raise SetupError(f"{name} names a folder that does not exist")
    return root


def stamp(at: dt.datetime) -> str:
    return at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def instant(raw: str) -> dt.datetime:
    return dt.datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.UTC)


def write_json(path: Path, body: object) -> None:
    """Whole or not at all, and readable by its owner alone."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _refs(path: Path, topic: str) -> list[str]:
    """One app's references; ValueError says why its file is not used."""
    if path.stat().st_size > MAX_WANTS_BYTES:
        raise ValueError("too large")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("v") != VERSION or raw.get("topic") != topic:
        raise ValueError("not a list of wants of format 1 on this topic")
    refs = raw.get("refs")
    if not isinstance(refs, list):
        raise ValueError("no refs")
    return [r for r in refs if isinstance(r, str) and REF.match(r)]


def read_wants(root: Path, topic: str) -> tuple[list[str], dict[str, str]]:
    """Every app's references, each once; and the apps whose file cannot be used, with why."""
    refs: set[str] = set()
    faults: dict[str, str] = {}
    for app in sorted(p for p in root.iterdir() if p.is_dir() and p.name != OWNER):
        path = app / "shared" / "wants" / f"{topic}.json"
        try:
            if path.is_file():
                refs.update(_refs(path, topic))
        except (OSError, ValueError, RecursionError) as e:
            faults[app.name] = str(e)
    return sorted(refs), faults


def feed_path(root: Path, usage: str, topic: str) -> Path:
    return root / OWNER / "shared" / usage / f"{topic}.json"


def previous(root: Path, usage: str, topic: str) -> list[dict]:
    """The records of the feed in place; none when it cannot be read."""
    try:
        raw = json.loads(feed_path(root, usage, topic).read_text(encoding="utf-8"))
        return [r for r in raw["records"] if isinstance(r, dict)] if raw["v"] == VERSION else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


def write_feed(root: Path, usage: str, topic: str, records: list[dict], now: dt.datetime) -> Path:
    if usage not in USAGES:
        raise ValueError(f"usage {usage!r}")
    if any(r.get("usage") != usage for r in records):
        raise ValueError(f"a record of another right of use in the {usage} feed")
    path = feed_path(root, usage, topic)
    write_json(path, {"v": VERSION, "topic": topic, "owner": OWNER, "written_at": stamp(now), "usage": usage,
                      "records": sorted(records, key=lambda r: r["record_id"])})
    return path
