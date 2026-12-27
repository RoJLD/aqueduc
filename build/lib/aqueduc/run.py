"""A run: read what the apps want, ask each source for its own references, write one feed per right of use."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from pathlib import Path

from . import feed
from .sources import ALL

TOPIC = "marche/cours"
MAX_REFS = 500
# A price a source no longer gives is kept this long, with its own date; after that the app collects it itself.
KEEP = dt.timedelta(days=7)


def _kept(root: Path, usage: str, new: list[dict], wanted: set[str], now: dt.datetime) -> list[dict]:
    """The former records still asked for, not too old, that this run did not replace."""
    have = {r["ref"] for r in new}
    out = []
    for r in feed.previous(root, usage, TOPIC):
        try:
            fresh = dt.timedelta(0) <= now - feed.instant(r["event_time"]) <= KEEP
            if r["ref"] in wanted and r["ref"] not in have and r["usage"] == usage and r["record_id"] and fresh:
                out.append(r)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def collect(root: Path, web, now: dt.datetime, env: Mapping[str, str],
            sources=ALL) -> tuple[dict[str, list[dict]], dict]:
    """The records by right of use, and the report. Nothing is written but the raw copies."""
    wants, bad_wants = feed.read_wants(root, TOPIC)
    refs = web.refs(wants[:MAX_REFS])
    records: dict[str, list[dict]] = {u: [] for u in feed.USAGES}
    faults: dict[str, str] = {f"wants of {app}": why for app, why in bad_wants.items()}
    faults.update(dict.fromkeys(wants[MAX_REFS:], f"more than {MAX_REFS} references"))
    known = {s.NAME for s in sources}
    faults.update({r: "no source of that name" for r in refs if r.split(":")[0] not in known})
    for source in sources:
        got = source.collect([r for r in refs if r.split(":")[0] == source.NAME], web, now, env)
        records[source.USAGE] += got.records
        faults.update(got.faults)
    return records, {"run": web.run, "topic": TOPIC, "wanted": len(wants), "faults": dict(sorted(faults.items()))}


def run(root: Path, web, now: dt.datetime, env: Mapping[str, str], sources=ALL) -> dict:
    """One collection, written. Both feeds are written each time: a missing file would read as « never collected »."""
    records, report = collect(root, web, now, env, sources)
    always = {r["ref"] for r in feed.previous(root, "open", TOPIC) if str(r.get("ref", "")).startswith("ecb:")}
    wanted = always | set(feed.read_wants(root, TOPIC)[0])
    counts = {}
    for usage in feed.USAGES:
        kept = _kept(root, usage, records[usage], wanted, now)
        feed.write_feed(root, usage, TOPIC, records[usage] + kept, now)
        counts[usage] = {"collected": len(records[usage]), "kept": len(kept)}
    return {**report, "feeds": counts}
