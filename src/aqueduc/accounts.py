"""The accounts of listed companies: asked for one by one, as prices are, and each read whole, as a list is.

``entreprises/comptes`` holds the companies the fiche names and those the apps want. What is known of each (its last
filing, when it was checked) is kept in ``<HUB_DATA>/etl/accounts.json``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import feed, lists
from .sources import sec

TOPIC = sec.TOPIC
MAX_REFS = 100  # a company is some hundreds of records
STATE = "accounts"


def wrong(ref: str) -> str | None:
    if sec.REF.match(ref):
        return None
    return f"accounts: {ref!r} is not a company the SEC knows by its CIK, ten figures, such as sec:0000000000"


def run(root: Path, web, now: dt.datetime, env: Mapping[str, str], *, extra: Sequence[str] = (),
        apps: bool = True) -> dict:
    """Each company checked once, and the feed written. One that fails leaves the others as they are."""
    asked, bad_wants = feed.read_wants(root, TOPIC) if apps else ([], {})
    wants = list(dict.fromkeys([*extra, *asked]))
    faults = {f"wants of {app}": why for app, why in bad_wants.items()}
    faults.update({ref: why for ref in wants if (why := wrong(ref))})
    good = [ref for ref in wants if ref not in faults]
    faults.update(dict.fromkeys(good[MAX_REFS:], f"more than {MAX_REFS} companies"))
    good = web.refs(good[:MAX_REFS])
    state, reader = lists.known(root, STATE), sec.Reader(env)
    records, kept, report = [], {}, {}
    for ref in good:
        company = sec.Company(ref, reader)
        rows, kept[ref], report[ref] = lists.one(company, root, web, now, state.get(ref, {}))
        if not company.whole:
            kept[ref] = {**kept[ref], "edition": None}  # read again at the next run
        if company.notes:
            report[ref]["notes"] = company.notes
        records += rows
    for usage in feed.USAGES:
        feed.write_feed(root, usage, TOPIC, records if usage == sec.USAGE else [], now)
    lists.remember(root, STATE, kept)
    return {"run": web.run, "topic": TOPIC, "wanted": len(wants), "faults": dict(sorted(faults.items())),
            "companies": report}


def failed(report: dict) -> bool:
    return bool(report["faults"]) or any("fault" in c for c in report["companies"].values())


def replay(web, now: dt.datetime, refs: Sequence[str]) -> dict:
    reader = sec.Reader({})
    return lists.replay(web, now, refs, [sec.Company(ref, reader) for ref in refs])
