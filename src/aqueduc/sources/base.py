"""What the sources share: a price as a record of the feed, and what a source could not give."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from ..feed import stamp
from ..raw import FetchError


@dataclass
class Got:
    records: list[dict] = field(default_factory=list)
    faults: dict[str, str] = field(default_factory=dict)  # a reference, or the source's name: why it gave nothing
    # The references the source did answer for, with nothing to give: asking again soon would say the same.
    none: set[str] = field(default_factory=set)


def price_record(*, ref: str, family: str, source: str, usage: str, price: object, currency: str,
                 event: dt.datetime, known: dt.datetime) -> dict:
    """A record, or ValueError: a price is a positive number, and is never known before it happened."""
    value = float(str(price))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"not a price: {price!r}")
    if known < event:
        raise ValueError("dated after it was read")
    return {"record_id": f"{ref}@{stamp(event)}", "entity_id": ref, "source_family": family, "event_time": stamp(event),
            "available_time": stamp(known), "source": source, "usage": usage, "ref": ref, "price": value,
            "currency": currency}


def instant_of(raw: str) -> dt.datetime:
    """An instant as a source writes it, to the second; ValueError without a time zone."""
    at = dt.datetime.fromisoformat(raw)
    if at.tzinfo is None:
        raise ValueError("a time without its zone")
    return at.astimezone(dt.UTC).replace(microsecond=0)


def position(lon: object, lat: object) -> dict:
    """A place on the globe, or none: a wrong one is left out, never guessed."""
    try:
        x, y = float(str(lon)), float(str(lat))
    except ValueError:
        return {"lon": None, "lat": None}
    good = math.isfinite(x) and math.isfinite(y) and abs(x) <= 180 and abs(y) <= 90 and (x, y) != (0, 0)
    return {"lon": x, "lat": y} if good else {"lon": None, "lat": None}


def week(now: dt.datetime) -> str:
    """The edition of a list whose publisher does not say when it changed: it is read once a week."""
    year, number, _ = now.isocalendar()
    return f"{year}-W{number:02d}"


def ask(web, url: str, pause: float, clean=None, tries: int = 3) -> tuple[bytes, dt.datetime]:
    """One page among many: a page that fails is asked again, unless its source said to stop."""
    for left in range(tries - 1, -1, -1):
        try:
            return web.get(url, pause=pause, clean=clean)
        except FetchError as e:
            if e.stop or not left:
                raise
    raise AssertionError("no try")


def enough(found: int, total: int) -> None:
    """A list that moves while its pages are read may lose a few rows, not more."""
    if found < 0.98 * total:
        raise FetchError(f"{found} rows read, {total} announced")
