"""The European Central Bank's euro reference rates: anyone may reuse them, the source quoted (docs/sources.md)."""

from __future__ import annotations

import csv
import datetime as dt
import io

from ..raw import FetchError
from .base import Got, price_record

NAME = "ecb"
USAGE = "open"
SOURCE = "BCE, taux de référence"
CURRENCIES = ("CHF", "DKK", "GBP", "JPY", "USD")
# Published around 16:00 in Frankfurt: 15:00 UTC in winter, and never too early in summer.
PUBLISHED = dt.time(15, 0, tzinfo=dt.UTC)
URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.{cur}.EUR.SP00.A?startPeriod={a}&endPeriod={b}&format=csvdata"


def fresh(read: dt.datetime, now: dt.datetime) -> bool:
    """What an app read is still worth showing: one rate a day, at an hour that varies."""
    return dt.timedelta(0) <= now - read < dt.timedelta(hours=1)


def collect(refs: list[str], web, now: dt.datetime, env) -> Got:
    """The last rate of each currency for one euro, as ``ecb:EUR/USD``; asked whatever the apps want."""
    got = Got()
    for ref in set(refs) - {f"ecb:EUR/{cur}" for cur in CURRENCIES}:
        got.faults[ref] = "not a rate this source is read for (docs/sources.md)"
        got.none.add(ref)
    url = URL.format(cur="+".join(CURRENCIES), a=(now - dt.timedelta(days=7)).date(), b=now.date())
    try:
        body, known = web.get(url)
        rows = list(csv.DictReader(io.StringIO(body.decode("utf-8"))))
    except (FetchError, UnicodeDecodeError) as e:
        got.faults[NAME] = str(e)
        return got
    for cur in CURRENCIES:
        try:
            last = max((r for r in rows if r["CURRENCY"] == cur and r["OBS_VALUE"]), key=lambda r: r["TIME_PERIOD"])
            event = min(dt.datetime.combine(dt.date.fromisoformat(last["TIME_PERIOD"]), PUBLISHED), known)
            got.records.append(price_record(ref=f"ecb:EUR/{cur}", family="F09.fx_reference", source=SOURCE, usage=USAGE,
                                            price=last["OBS_VALUE"], currency=cur, event=event, known=known))
        except (KeyError, TypeError, ValueError) as e:
            got.faults[f"ecb:EUR/{cur}"] = f"no usable rate ({type(e).__name__})"
    return got
