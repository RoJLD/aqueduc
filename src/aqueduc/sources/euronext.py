"""Euronext's closes, read in the trades it publishes free of charge, fifteen minutes late (docs/sources.md).

``euronext:PAR.FR0000120271``: the city, then the title's ISIN. The close is the last ordinary trade of the day: the
closing auction's, or the last one before it for a title the auction did not trade.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import zipfile

from ..raw import FetchError
from .base import Got, price_record

NAME = "euronext"
USAGE = "personal"
REF = re.compile(r"^euronext:([A-Z]{3})\.([A-Z]{2}[A-Z0-9]{9}[0-9])$")
# The cities read, and their venues: the regulated market and Euronext Growth or Access.
CITIES = {"PAR": {"XPAR", "ALXP", "XMLI"}, "AMS": {"XAMS"}, "BRU": {"XBRU", "ALXB", "MLXB"},
          "LIS": {"XLIS", "ALXL", "ENXL"}}
KINDS = ("EQUITIES", "ETFS_FUNDS")  # an ISIN does not say which: the second is asked for what the first lacks
URL = "https://marketdata.euronext.com/data-reporting-service/trades-file/download/{kind}/SINCE_PREVIOUS_TRADING_DAY/{city}"
# The last trades are at 17:40 in Paris, 16:40 UTC in winter, and are published within fifteen minutes.
DAY_OVER = dt.time(17, 15)
NO_TRADE = "no trade in the last two trading days"
MAX_CSV = 1024 * 1024 * 1024
# An ordinary trade of the order book: not negotiated, nor at a reference price, nor cancelled or amended.
ORDINARY = {"MifidPriceNotation": "MONE", "MmtMarketMechanism": "1", "MmtNegotiationIndicator": "-",
            "MmtModificationIndicator": "-", "MmtBenchMarkIndicator": "-", "MmtContributionToPrice": "-",
            "MissingPrice": ""}

Close = tuple[dt.datetime, str, str]  # when, the price, the currency


def fresh(read: dt.datetime, now: dt.datetime) -> bool:
    """What an app read is still worth showing: no trading day ended since, and a city's file is several megabytes."""
    day = now if now.time() >= DAY_OVER else now - dt.timedelta(days=1)
    while day.weekday() > 4:
        day -= dt.timedelta(days=1)
    return dt.datetime.combine(day.date(), DAY_OVER, dt.UTC) <= read <= now


def _rows(body: bytes):
    """The file's trades, one at a time: it holds hundreds of thousands."""
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        name, = z.namelist()
        if z.getinfo(name).file_size > MAX_CSV:
            raise ValueError("too large")
        with io.TextIOWrapper(z.open(name), "utf-8") as text:
            lines = (line for line in text if line.strip())
            next(lines, None)  # Euronext's notice
            yield from csv.DictReader(lines)


def _closes(body: bytes, isins: set[str], venues: set[str], known: dt.datetime) -> dict[str, Close]:
    """Each title's last ordinary trade of a day that is over: when, the price, the currency."""
    over = known.date() if known.time() >= DAY_OVER else known.date() - dt.timedelta(days=1)
    out: dict[str, Close] = {}
    for r in _rows(body):
        isin = r["MifidInstrumentID"]
        if isin not in isins or r["Venue"] not in venues or any(r[k] != v for k, v in ORDINARY.items()):
            continue
        at = dt.datetime.fromisoformat(r["TradingDateTime"])
        if at.date() <= over and (isin not in out or at >= out[isin][0]):
            out[isin] = (at, r["MifidPrice"], r["MifidCurrency"])
    return out


def _city(city: str, isins: set[str], web, got: Got) -> None:
    left, why = set(isins), NO_TRADE
    for kind in KINDS:
        if not left:
            return
        try:
            body, known = web.get(URL.format(kind=kind, city=city), pause=2.0)
            closes = _closes(body, left, CITIES[city], known)
        except FetchError as e:
            why = str(e)
            if e.stop:
                break
            continue
        except (KeyError, TypeError, ValueError, zipfile.BadZipFile) as e:
            why = f"no usable file ({type(e).__name__})"
            continue
        for isin, (at, price, currency) in closes.items():
            ref = f"euronext:{city}.{isin}"
            try:
                got.records.append(price_record(ref=ref, family="F10.close", source="Euronext", usage=USAGE,
                                                price=price, currency=currency, event=at, known=known))
                left.discard(isin)
            except ValueError as e:
                got.faults[ref] = f"no usable close ({type(e).__name__})"
    for isin in left:
        ref = f"euronext:{city}.{isin}"
        got.faults.setdefault(ref, why)
        if got.faults[ref] == NO_TRADE:
            got.none.add(ref)


def collect(refs: list[str], web, now: dt.datetime, env) -> Got:
    """One file per city and kind, whatever the number of titles; nothing is asked when no app wants one."""
    got = Got()
    cities: dict[str, set[str]] = {}
    for ref in refs:
        title = REF.match(ref)
        if title and title[1] in CITIES:
            cities.setdefault(title[1], set()).add(title[2])
        else:
            got.faults[ref] = "not a city and an ISIN this source is read for (docs/sources.md)"
    for city, isins in sorted(cities.items()):
        _city(city, isins, web, got)
    return got
