"""The characteristics of vehicles: asked for one by one, as prices are, from every source that may know them.

``vehicules/fiches`` holds one record a source and a variant, for the vehicles the fiche names and those the apps want.
Two sources that disagree both stay. A sheet describes a model, never somebody's own vehicle. What is known of each is
kept in ``<HUB_DATA>/etl/vehicles.json``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path

from . import __version__, feed, lists
from .sources import astra, carlab, faa, rdw, wikipedia, wikipedia_fr
from .sources.sheets import KINDS, TOPIC, Reader, Want, want

ALL = (carlab.Yearly, carlab.Today, rdw.Register, astra.Approvals, faa.Types, wikipedia.Pages, wikipedia_fr.Pages)
MAX_REFS = 100
STATE = "vehicles"


def wrong(ref: str) -> str | None:
    if want(ref):
        return None
    return (f"vehicles: {ref!r} is not a vehicle, such as car:ford/mondeo/2007 or car:ford/mondeo/2007/96kW "
            f"(kinds: {', '.join(KINDS)})")


class _Source:
    """One vehicle in one source, read as a list is (lists.py)."""

    TOPIC, USAGE = TOPIC, "open"

    def __init__(self, inner) -> None:
        self.inner, self.absent, self._last = inner, False, None
        self.SOURCE = inner.SOURCE

    def named(self, w: Want) -> _Source:
        self.NAME = f"{w.ref}:{self.inner.NAME}"
        return self

    def edition(self, web, now: dt.datetime) -> str:
        self._last = self._last or self.inner.edition(web, now)
        return self._last

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        rows = self.inner.collect(web, now, last)
        self.absent = not rows
        return rows

    def still(self, record: dict, now: dt.datetime) -> bool:
        return True


def _sources(w: Want, reader: Reader, now: dt.datetime, sources) -> list[_Source]:
    mine = [s(w, reader) for s in sources if w.kind in s.KINDS]
    return [_Source(s).named(w) for s in mine if s.covers(now)]


def _one(source: _Source, root: Path, web, now: dt.datetime, entry: dict) -> tuple[list[dict], dict, dict]:
    """The rows, what is remembered, what is reported.

    A source that does not know the vehicle is not a fault, and is asked again only when it changed.
    """
    if entry.get("absent") and entry.get("by") == __version__:
        try:
            if source.edition(web, now) == entry["edition"]:
                return [], entry, {"edition": entry["edition"], "rows": 0, "new": False}
        except lists.TROUBLE:
            pass  # said just below
    rows, entry, said = lists.one(source, root, web, now, {k: v for k, v in entry.items() if k != "absent"})
    if source.absent and not rows:
        last = source.edition(web, now)
        return [], {"edition": last, "by": __version__, "absent": True}, {"edition": last, "rows": 0, "new": True}
    return rows, entry, said


def run(root: Path, web, now: dt.datetime, *, extra: Sequence[str] = (), apps: bool = True, sources=ALL) -> dict:
    """Each vehicle checked once in each source, and the feed written. One that fails leaves the others as they are."""
    asked, bad_wants = feed.read_wants(root, TOPIC) if apps else ([], {})
    wants = list(dict.fromkeys([*extra, *asked]))
    faults = {f"wants of {app}": why for app, why in bad_wants.items()}
    faults.update({ref: why for ref in wants if (why := wrong(ref))})
    good = [ref for ref in wants if ref not in faults]
    faults.update(dict.fromkeys(good[MAX_REFS:], f"more than {MAX_REFS} vehicles"))
    state, refs = lists.known(root, STATE), web.refs(good[:MAX_REFS])
    reader = Reader([w for ref in refs if (w := want(ref))])
    records, kept, report = [], {}, {}
    for ref in refs:
        report[ref] = {}
        for source in _sources(want(ref), reader, now, sources):
            former = state.get(source.NAME)
            rows, kept[source.NAME], report[ref][source.inner.NAME] = _one(
                source, root, web, now, former if isinstance(former, dict) else {})
            records += rows
    for usage in feed.USAGES:
        feed.write_feed(root, usage, TOPIC, records if usage == "open" else [], now)
    lists.remember(root, STATE, kept)
    unknown = [ref for ref, by in report.items() if not any(s["rows"] for s in by.values())]
    return {"run": web.run, "topic": TOPIC, "wanted": len(wants), "faults": dict(sorted(faults.items())),
            "vehicles": report, "unknown": unknown}


def failed(report: dict) -> bool:
    return bool(report["faults"]) or any("fault" in s for by in report["vehicles"].values() for s in by.values())


def replay(web, now: dt.datetime, refs: Sequence[str], sources=ALL) -> dict:
    reader = Reader([w for ref in refs if (w := want(ref))])
    return lists.replay(web, now, [s.NAME for ref in refs for s in _sources(want(ref), reader, now, sources)],
                        [s for ref in refs for s in _sources(want(ref), reader, now, sources)])
