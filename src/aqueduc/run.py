"""A run: read what the apps want, ask each source for its own references, write one feed per right of use."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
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
            sources=ALL, *, extra: Sequence[str] = (), apps: bool = True,
            rights: Sequence[str] = feed.USAGES) -> tuple[dict[str, list[dict]], dict]:
    """The records by right of use, and the report. Nothing is written but the raw copies.

    ``extra``: references asked beside the apps', first when there are too many; ``apps``: False leaves the apps' own
    out. A source whose right of use is not in ``rights`` is not asked.
    """
    asked, bad_wants = feed.read_wants(root, TOPIC) if apps else ([], {})
    wants = list(dict.fromkeys([*extra, *asked]))
    refs = web.refs(wants[:MAX_REFS])
    records: dict[str, list[dict]] = {u: [] for u in feed.USAGES}
    faults: dict[str, str] = {f"wants of {app}": why for app, why in bad_wants.items()}
    faults.update(dict.fromkeys(wants[MAX_REFS:], f"more than {MAX_REFS} references"))
    known = {s.NAME for s in sources}
    faults.update({r: "no source of that name" for r in refs if r.split(":")[0] not in known})
    for source in sources:
        mine = [r for r in refs if r.split(":")[0] == source.NAME]
        if source.USAGE not in rights:
            faults.update(dict.fromkeys(mine, "for its reader's personal use alone (docs/sources.md)"))
            continue
        got = source.collect(mine, web, now, env)
        records[source.USAGE] += got.records
        faults.update(got.faults)
    return records, {"run": web.run, "topic": TOPIC, "wanted": len(wants), "faults": dict(sorted(faults.items()))}


def run(root: Path, web, now: dt.datetime, env: Mapping[str, str], sources=ALL, *, extra: Sequence[str] = (),
        apps: bool = True, rights: Sequence[str] = feed.USAGES) -> dict:
    """One collection, written. Both feeds are written each time: a missing file would read as « never collected »."""
    records, report = collect(root, web, now, env, sources, extra=extra, apps=apps, rights=rights)
    always = {r["ref"] for r in feed.previous(root, "open", TOPIC) if str(r.get("ref", "")).startswith("ecb:")}
    wanted = always | set(extra) | (set(feed.read_wants(root, TOPIC)[0]) if apps else set())
    counts = {}
    for usage in feed.USAGES:
        kept = _kept(root, usage, records[usage], wanted, now)
        feed.write_feed(root, usage, TOPIC, records[usage] + kept, now)
        counts[usage] = {"collected": len(records[usage]), "kept": len(kept)}
    return {**report, "feeds": counts}
