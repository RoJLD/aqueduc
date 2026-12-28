"""Whole lists: a topic every app reads the same way, such as the waste sites of a country.

A price is asked for by its reference; a list is taken whole, and only when its publisher changed it. What is known of
each list (its edition, the last time it could be checked) is kept in ``<HUB_DATA>/etl/lists.json``.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import __version__, feed
from .raw import FetchError
from .run import KEEP
from .sources import ademe, companies, contracts, georisques, haulage, sitadel

ALL = (ademe, sitadel.DEMOLITION, sitadel.PREMISES, sitadel.HOUSING, companies, haulage, georisques, contracts)
TOPICS = tuple(dict.fromkeys(s.TOPIC for s in ALL))
# A new edition with fewer rows than this share of the last one is taken for a broken answer.
SHRINK = 0.7
TROUBLE = (FetchError, ValueError, KeyError, TypeError, AttributeError)


def known(root: Path, name: str = "lists") -> dict:
    """What was kept of each list the last time: its edition, its rows, when it was checked."""
    try:
        raw = json.loads((root / feed.OWNER / f"{name}.json").read_text(encoding="utf-8"))
        return raw["lists"] if raw["v"] == 1 and isinstance(raw["lists"], dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def remember(root: Path, name: str, state: dict) -> None:
    feed.write_json(root / feed.OWNER / f"{name}.json", {"v": 1, "lists": state})


def _former(root: Path, source, now: dt.datetime) -> list[dict]:
    """The source's rows in the feed in place, without those that have aged out of it."""
    out = []
    for r in feed.previous(root, source.USAGE, source.TOPIC):
        try:
            mine = r["entity_id"] == source.NAME or r["entity_id"].startswith(f"{source.NAME}:")
            if mine and r["usage"] == source.USAGE and source.still(r, now):
                out.append(r)
        except TROUBLE:
            continue
    return out


def _checked_lately(entry: dict, now: dt.datetime) -> bool:
    try:
        return dt.timedelta(0) <= now - feed.instant(entry["checked"]) <= KEEP
    except TROUBLE:
        return False


def _collect(source, web, now: dt.datetime, last: str, root: Path | None = None) -> list[dict]:
    """The rows, given the open topics in place that the source looks things up in (``RECALLS``), if any."""
    if topics := getattr(source, "RECALLS", ()):
        return source.collect(web, now, last, {t: feed.previous(root, "open", t) for t in topics} if root else {})
    return source.collect(web, now, last)


def one(source, root: Path, web, now: dt.datetime, entry: dict) -> tuple[list[dict], dict, dict]:
    """A list's rows, what is now known of it, and its line of the report."""
    former = _former(root, source, now)
    entry = entry if isinstance(entry, dict) else {}
    try:
        last = source.edition(web, now)
        if former and entry.get("edition") == last and entry.get("by") == __version__:
            return former, {**entry, "checked": feed.stamp(now)}, {"edition": last, "rows": len(former), "new": False}
        rows = _collect(source, web, now, last, root)
        # Another version may have chosen its rows otherwise: its count says nothing.
        least = SHRINK * entry.get("rows", 0) if entry.get("by") == __version__ else 1
        if len(rows) < max(least, 1):
            raise FetchError(f"{len(rows)} rows, {entry.get('rows', 0)} before: not taken")
    except TROUBLE as e:
        why = str(e) if isinstance(e, FetchError) else f"unexpected answer ({type(e).__name__})"
        kept = former if _checked_lately(entry, now) else []
        return kept, entry, {"edition": entry.get("edition"), "rows": len(kept), "new": False, "fault": why}
    known = {"edition": last, "by": __version__, "rows": len(rows), "checked": feed.stamp(now)}
    return rows, known, {"edition": last, "rows": len(rows), "new": True}


def run(root: Path, web, now: dt.datetime, topics: tuple[str, ...] = TOPICS, sources=ALL) -> dict:
    """The lists of these topics, checked once and written. A list that fails leaves the others as they are."""
    state, report = known(root), {}
    web.refs([s.NAME for s in sources if s.TOPIC in topics])
    for topic in topics:
        rows: dict[str, list[dict]] = {u: [] for u in feed.USAGES}
        for source in (s for s in sources if s.TOPIC == topic):
            got, state[source.NAME], report[source.NAME] = one(source, root, web, now, state.get(source.NAME, {}))
            rows[source.USAGE] += got
        for usage in feed.USAGES:
            feed.write_feed(root, usage, topic, rows[usage], now)
    remember(root, "lists", state)
    return {"run": web.run, "topics": list(topics), "lists": report}


def replay(web, now: dt.datetime, names: list[str], sources=ALL) -> dict:
    """The rows of a former run, from its raw copies. A list that had not changed that day has none."""
    out: dict = {"run": web.run, "faults": {}, "records": {}}
    for source in (s for s in sources if s.NAME in names):
        try:
            out["records"][source.NAME] = _collect(source, web, now, source.edition(web, now))
        except TROUBLE as e:
            out["faults"][source.NAME] = str(e) if isinstance(e, FetchError) else type(e).__name__
    return out
