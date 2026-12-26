"""Stooq's daily closes, with the person's own free key: personal use (docs/sources.md).

The key is read from ``AQUEDUC_STOOQ_KEY`` and never written anywhere. Without it nothing is asked: the apps then use
their own collection for these titles.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re

from ..raw import FetchError
from .base import Got, price_record

NAME = "stooq"
USAGE = "personal"
KEY = "AQUEDUC_STOOQ_KEY"
SYMBOL = re.compile(r"^stooq:([A-Za-z0-9_-]{1,15})\.([A-Za-z]{2})$")
# Per market: the currency Stooq writes its closes in, and the close in UTC, the later of its summer and winter hours,
# so that a close is never dated before it happened. London is left out: its titles are quoted in pence or in pounds.
MARKETS = {
    "us": ("USD", dt.time(21, 0, tzinfo=dt.UTC)),
    "de": ("EUR", dt.time(16, 35, tzinfo=dt.UTC)),
    "jp": ("JPY", dt.time(6, 30, tzinfo=dt.UTC)),
    "hk": ("HKD", dt.time(8, 10, tzinfo=dt.UTC)),
    "hu": ("HUF", dt.time(16, 10, tzinfo=dt.UTC)),
}
URL = "https://stooq.com/q/d/l/?s={symbol}&d1={a:%Y%m%d}&d2={b:%Y%m%d}&i=d"
OVER_QUOTA = "Exceeded the daily hits limit"


def fresh(read: dt.datetime, now: dt.datetime) -> bool:
    """What an app read is still worth showing: one close a day, and a daily quota."""
    return dt.timedelta(0) <= now - read < dt.timedelta(hours=1)


def _last_close(body: bytes, close: dt.time, known: dt.datetime) -> tuple[str, dt.datetime]:
    """The last close already past when it was read: a day still trading is left out."""
    text = body.decode("utf-8", "replace")
    if OVER_QUOTA in text:
        raise FetchError("stooq.com: the day's quota is spent", stop=True)
    days = [(dt.datetime.combine(dt.date.fromisoformat(r["Date"]), close), r["Close"])
            for r in csv.DictReader(io.StringIO(text))]
    past = [(at, price) for at, price in days if at <= known]
    if not past:
        raise ValueError("no close")
    at, price = max(past)
    return price, at


def collect(refs: list[str], web, now: dt.datetime, env) -> Got:
    got = Got()
    key = (env.get(KEY) or "").strip()
    for i, ref in enumerate(refs):
        title = SYMBOL.match(ref)
        market = MARKETS.get(title[2].lower()) if title else None
        if not market:
            got.faults[ref] = "a market this source is not read for (docs/sources.md)"
            continue
        if web.needs_key and not key:
            got.faults[ref] = f"{KEY} is not set"
            continue
        url = URL.format(symbol=f"{title[1]}.{title[2]}".lower(), a=now - dt.timedelta(days=10), b=now)
        try:
            body, known = web.get(url, secret={"apikey": key}, pause=1.0)
            price, event = _last_close(body, market[1], known)
            got.records.append(price_record(ref=ref, family="F10.close", source="Stooq", usage=USAGE, price=price,
                                            currency=market[0], event=event, known=known))
        except FetchError as e:
            got.faults[ref] = str(e)
            if e.stop:
                got.faults.update(dict.fromkeys(refs[i:], str(e)))
                break
        except (KeyError, TypeError, ValueError) as e:
            got.faults[ref] = f"no usable close ({type(e).__name__})"
    return got
