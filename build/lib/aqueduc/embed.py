"""The readers inside another app: no common folder, no other app, no setting read from the environment.

The records are the feed's own (feed format 1), so that an app reads a price of its own collection and one of
Aqueduc's file with the same code.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, feed
from .raw import Direct
from .run import KEEP
from .sources import ALL, stooq
from .sources.base import Got

CACHE = "aqueduc-prices.json"
RETRY = dt.timedelta(minutes=1)  # a source that failed is not asked again before
_one_at_a_time = threading.Lock()  # two pages of an app ask once: the second finds the first's answer


@dataclass
class Prices:
    """``records``: a reference, its price as in the feed. ``faults``: a reference, why it has no new price.

    A reference may be in both: the source gave nothing new, and its last price is returned with its own date.
    """

    records: dict[str, dict] = field(default_factory=dict)
    faults: dict[str, str] = field(default_factory=dict)


def _recent(raw: str, now: dt.datetime) -> bool:
    return dt.timedelta(0) <= now - feed.instant(raw) <= KEEP


def _usable(e: dict, now: dt.datetime) -> bool:
    """An entry as ``prices`` writes it; ValueError, KeyError or TypeError when it is not one."""
    if e["record"] is not None:
        feed.instant(e["record"]["event_time"])
    return _recent(e["at"], now) and isinstance(e["answered"], bool) and isinstance(e["fault"], str | None)


def _load(path: Path | None, now: dt.datetime) -> dict[str, dict]:
    """What was read lately, by reference; nothing when the file is another version's or cannot be read."""
    if path is None:
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["by"] != __version__:
            return {}
        return {ref: e for ref, e in raw["read"].items() if _usable(e, now)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _save(path: Path | None, read: dict[str, dict]) -> None:
    if path is not None:
        try:
            feed.write_json(path, {"by": __version__, "read": read})
        except OSError:
            pass  # a full or read-only disk costs another request, never a price


def _still(source, entry: dict | None, now: dt.datetime) -> bool:
    """No need to ask: the source would say the same, or it failed a moment ago."""
    if entry is None:
        return False
    at = feed.instant(entry["at"])
    return source.fresh(at, now) if entry["answered"] else dt.timedelta(0) <= now - at < RETRY


def _ask(source, refs: list[str], web, now: dt.datetime, env: dict[str, str]) -> Got:
    try:
        return source.collect(refs, web, now, env)
    except Exception as e:  # an app shows its page whatever a source answers
        return Got(faults={source.NAME: f"unexpected answer ({type(e).__name__})"})


def prices(refs: Iterable[str], *, personal: bool, cache: Path | str | None = None, stooq_key: str | None = None,
           web: Direct | None = None) -> Prices:
    """The last price of each reference (``ecb:EUR/USD``, ``binance:BTC/EUR``, ``euronext:PAR.<ISIN>``...).

    ``personal``: True when the prices are for the personal use of the person who runs the app. False asks only the
    sources anyone may use, a company included; the others are refused before any request (docs/sources.md).
    ``cache``: a folder of the app where the last answers are kept. Without it nothing is written, and every call asks
    the sources again: several megabytes for each Euronext city.
    ``web``: for an app's tests, ``Direct(get=...)`` with invented answers.

    It never raises because of a source: what is missing is in ``faults``.
    """
    web = web or Direct()
    path = Path(cache) / CACHE if cache is not None else None
    wanted: dict[str, list[str]] = {}
    for ref in sorted(set(refs)):
        wanted.setdefault(ref.split(":")[0], []).append(ref)
    out = Prices()
    with _one_at_a_time:
        now = web.now()
        read = _load(path, now)
        changed = False
        for source in ALL:
            mine = wanted.pop(source.NAME, [])
            if source.USAGE == "personal" and not personal:
                out.faults.update(dict.fromkeys(mine, "for its reader's personal use alone (personal=True)"))
                continue
            ask = [ref for ref in mine if not _still(source, read.get(ref), now)]
            if ask:
                changed = True
                got = _ask(source, ask, web, now, {stooq.KEY: stooq_key or ""})
                new = {r["ref"]: r for r in got.records}
                for ref in ask:
                    fault = None if ref in new else got.faults.get(ref) or got.faults.get(source.NAME) or "no price"
                    read[ref] = {"at": feed.stamp(now), "answered": ref in new or ref in got.none, "fault": fault,
                                 "record": new.get(ref) or read.get(ref, {}).get("record")}
            known = web.now()  # a price may be of a moment after the call began
            for ref in mine:
                record, fault = read[ref]["record"], read[ref]["fault"]
                if record and _recent(record["event_time"], known):
                    out.records[ref] = record
                elif not fault:
                    fault = f"its last price is more than {KEEP.days} days old"
                if fault:
                    out.faults[ref] = fault
        if changed:
            _save(path, read)
    for unknown in wanted.values():
        out.faults.update(dict.fromkeys(unknown, "no source of that name"))
    return out
