# Aqueduc

One collection of public data for the apps that delegate theirs. An app keeps its own collection; a setting lets it read
Aqueduc's file first, and it takes over again for whatever that file lacks. An app in Python can also
[carry Aqueduc's readers](#in-another-app) and need nothing beside it. (Called the Grand ETL until 2026-12-26.)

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

## In another app

The readers work alone: no common folder, no other app, no dependency. An app pins one version, in its `pyproject.toml`:

```toml
dependencies = ["aqueduc @ https://github.com/RoJLD/aqueduc/archive/refs/tags/v0.2.0.zip"]
```

```python
import aqueduc

got = aqueduc.prices(["ecb:EUR/USD", "binance:BTC/EUR", "euronext:PAR.<ISIN>"], personal=True, cache=my_data_folder)
got.records["binance:BTC/EUR"]["price"]   # the feed's own records: price, currency, event_time, source, usage
got.faults                                # why a reference has no new price; a source never raises
```

- **`personal`** has no default. `True`: the prices are for the personal use of the person who runs the app. `False`: the
  sources anyone may use, a company included, today the ECB alone; the others are not even asked.
- **`cache`** is a folder of the app. The last answers are kept there, and a source is asked again only when it may say
  something new: 5 minutes for Binance, an hour for the ECB and Stooq, the end of the next trading day for Euronext. The
  file names the titles that were asked for: it belongs with the app's private data. Without `cache` nothing is written,
  and every call downloads Euronext's files again.
- A source that fails leaves the last price for seven days, with its own date: it is then in `records` and in `faults`.
- Stooq needs the person's own key: `stooq_key=...`. It is never kept.
- The first call may take a minute or more: Euronext prepares its file when asked. Call it outside the page's own thread.
- In the app's tests: `web=aqueduc.Direct(get=lambda url: b"...")`, without the network.

`prices`, `Prices`, `Direct` and `__version__` are what an app may rely on. A version that changes them, or the meaning of
a record, has another second number (0.3.0). What an app may do with each source is in
[docs/sources.md](docs/sources.md): **read it before giving the app to someone else.**

## Large files, through an engine

A file is not a price: it is asked for once, comes in its own time, and is kept whole. Aqueduc keeps the requests, the
checks and the filing; a separate program fetches. Today that is [qBittorrent](https://www.qbittorrent.org) 5.2 or later,
for a `.torrent` that holds one file. It holds no key of Aqueduc's and needs no access to the common folder.

```sh
export AQUEDUC_QBT_URL=http://127.0.0.1:8080   # https, or http on a private address
export AQUEDUC_QBT_KEY=...                     # qBittorrent's API key: it gives every right over it
export AQUEDUC_QBT_FOLDER=/full/path           # its downloads folder, as Aqueduc sees it; reading it is enough
export AQUEDUC_FILES_MAX_GB=20                 # no default: nothing is fetched until you choose
aqueduc ask image.torrent --sha256 <64 figures> --usage open --source https://... --licence "..."
aqueduc fetch    # one step: hands over, looks, checks, files. It never waits: run it again later
aqueduc files    # where each one stands
```

- A request needs the publisher's SHA-256, a source, a licence and a right of use.
- When the file is complete it is copied, checked and filed under its SHA-256, in `open` or `personal`. One whose
  SHA-256 differs goes to `quarantine`. Nothing is opened, run or deleted.
- The limit counts what was handed over, filed and quarantined. A file that does not fit waits. qBittorrent's own copy is
  counted nowhere: with it, a file takes twice its size.
- qBittorrent shares back up to a ratio of 1, then stops. What you add to it yourself is left alone.
- An engine that does not answer is a fault on the request; `aqueduc run` does not depend on it.
- Run one `fetch` at a time.

To try it on a Linux machine first, `tools/qbittorrent-trial.sh` keeps everything in one folder and takes it away again:
`check` changes nothing, then `start`, `first` (one Ubuntu image, 4.1 GB), `status`, `stop` and `remove`.

qBittorrent refuses a request whose port is not its own: in a container, give it the same port inside and outside.

Ask only for what you have the right to copy. The others who share a file see your internet address.

## The files

All in the common folder that `HUB_DATA` names:

| File | Who writes it |
|---|---|
| `<app>/shared/wants/marche/cours.json` | the app: public references alone (`euronext:PAR.<ISIN>`, `stooq:AAPL.US`, `binance:BTC/USDT`) |
| `etl/shared/open/marche/cours.json` | Aqueduc: what anyone may use |
| `etl/shared/personal/marche/cours.json` | Aqueduc: what is for its owner's personal use |
| `etl/files/` | Aqueduc: the requests, their `.torrent` files, and what was filed (`open/`, `personal/`, `quarantine/`) |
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
