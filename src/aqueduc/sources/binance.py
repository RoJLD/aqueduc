"""Binance's public market data, no key: personal, non-commercial use (docs/sources.md)."""

from __future__ import annotations

import datetime as dt
import json
import re

from ..raw import FetchError
from .base import Got, price_record

NAME = "binance"
USAGE = "personal"
PAIR = re.compile(r"^binance:([A-Z0-9]{1,15})/([A-Z0-9]{2,10})$")
URL = "https://data-api.binance.vision/api/v3/ticker/24hr?symbol={symbol}"


def fresh(read: dt.datetime, now: dt.datetime) -> bool:
    """What an app read is still worth showing: a pair trades all day."""
    return dt.timedelta(0) <= now - read < dt.timedelta(minutes=5)


def collect(refs: list[str], web, now: dt.datetime, env) -> Got:
    """The last trade of each pair, in the pair's own quote: USDT is not USD."""
    got = Got()
    for i, ref in enumerate(refs):
        pair = PAIR.match(ref)
        if not pair:
            got.faults[ref] = "not a pair such as binance:BTC/USDT"
            continue
        symbol = pair[1] + pair[2]
        try:
            body, known = web.get(URL.format(symbol=symbol), pause=0.2)
            said = json.loads(body)
            if said["symbol"] != symbol:
                raise ValueError("another pair")
            event = min(dt.datetime.fromtimestamp(int(said["closeTime"]) // 1000, dt.UTC), known)
            got.records.append(price_record(ref=ref, family="F10.crypto_spot", source="Binance", usage=USAGE,
                                            price=said["lastPrice"], currency=pair[2], event=event, known=known))
        except FetchError as e:
            got.faults[ref] = str(e)
            if e.stop:
                got.faults.update(dict.fromkeys(refs[i:], str(e)))
                break
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as e:
            got.faults[ref] = f"no usable price ({type(e).__name__})"
    return got
