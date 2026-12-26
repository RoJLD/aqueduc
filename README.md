# Aqueduc

One collection of public data for the apps that delegate theirs. An app keeps its own collection; a setting lets it read
Aqueduc's file first, and it takes over again for whatever that file lacks. (Called the Grand ETL until 2026-12-26.)

Today it collects one topic, `marche/cours` (prices):

| Source | What | Right of use | Key |
|---|---|---|---|
| European Central Bank | euro reference rates (CHF, DKK, GBP, JPY, USD) | `open` | none |
| Binance, public market data | last trade of a crypto pair | `personal` | none |
| Euronext, published trades | daily close (Paris, Amsterdam, Brussels, Lisbon), by ISIN | `personal` | none |
| Stooq | daily close (US, Germany, Japan, Hong Kong, Hungary) | `personal` | a free key of your own |

The terms each one was read in are in [docs/sources.md](docs/sources.md). No paid service.

## Run it

Python 3.12 or later, no dependency.

```sh
pip install .
export HUB_DATA=/full/path/of/the/common/folder      # PowerShell: $env:HUB_DATA = '...'
export AQUEDUC_STOOQ_KEY=...                         # optional: without it Stooq is not asked
aqueduc wants     # what the apps ask for
aqueduc run       # collect once, write the feeds
aqueduc replay 20261205T060000Z    # read a former run again without the network; writes nothing
```

`run` prints a report: what was collected, what was kept, and why a reference gave nothing. It exits with 1 when nothing
at all could be collected, 2 when something has to be set first. Nothing schedules it: run it once a day, after the closes.

## The files

All in the common folder that `HUB_DATA` names:

| File | Who writes it |
|---|---|
| `<app>/shared/wants/marche/cours.json` | the app: public references alone (`euronext:PAR.<ISIN>`, `stooq:AAPL.US`, `binance:BTC/USDT`) |
| `etl/shared/open/marche/cours.json` | Aqueduc: what anyone may use |
| `etl/shared/personal/marche/cours.json` | Aqueduc: what is for its owner's personal use |
| `etl/raw/<run>/` | Aqueduc: each answer as it came, its SHA-256, and the references of the run |

The feeds are the hub kit's format 1. `etl` is the role: the project's name does not enter the format.

- A price has the date it is of (`event_time`) and the time it was read (`available_time`). A day still trading is not a close.
- A source that fails leaves its last prices in the feed for seven days, with their own date.
- A record of one right of use is refused in the other's file. **A company is given the `open` folder alone.**
- The raw copies are never deleted by Aqueduc.

## What never enters the repository

Keys, settings, wants and data never enter it: they live in the environment and
in the common folder. A key is sent to its source and written nowhere, errors included; a test checks it. The tests use
invented data and no network.

```sh
pip install -e ".[dev]" && ruff check . && pytest --cov=aqueduc
```

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md): free for any noncommercial purpose. A paid use needs a commercial licence first
([NOTICE](NOTICE)). It covers the code; the data keep the terms of their sources ([docs/sources.md](docs/sources.md)).
