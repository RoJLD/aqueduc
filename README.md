# Aqueduc

One collection of public data for the apps that delegate theirs. An app keeps its own collection; a setting lets it read
Aqueduc's file first, and it takes over again for whatever that file lacks. An app in Python can also
[carry Aqueduc's readers](#in-another-app) and need nothing beside it. (Called the Grand ETL until 2026-12-26.)

Seven families: prices, asked for one by one (`marche/cours`), the [accounts of listed companies](#accounts-of-listed-companies),
the [characteristics of vehicles](#characteristics-of-vehicles), [photos, sounds, videos and documents](#photos-sounds-videos-and-documents)
with their credits, [whole lists](#whole-lists), on waste and on road haulage, [the pages of a site](#the-pages-of-a-site) you have
the right to read, and [pieces of a planet](#pieces-of-a-planet).

The prices:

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
aqueduc run       # collect the prices once, write the feeds
aqueduc accounts  # read the accounts of the companies the apps want
aqueduc vehicles  # read the characteristics of the vehicles the apps want
aqueduc lists     # check the whole lists, download what changed
aqueduc maps      # cut the pieces of planets asked for in etl/maps
aqueduc replay 20261205T060000Z    # read a former run again without the network; writes nothing
```

`run` prints a report: what was collected, what was kept, and why a reference gave nothing. It exits with 1 when nothing
at all could be collected, 2 when something has to be set first. Run it once a day, after the closes, or [let a task do it](#every-day-by-itself).

## A fiche

A fiche says in one file what to collect, for whose use and where. It is written in TOML, and holds no key.

```toml
fiche = 1                                # the format
name = "my-rates"
usage = "company"                        # or "personal"
prices = ["ecb:EUR/USD", "ecb:EUR/CHF"]
lists = ["dechets/sites"]
accounts = []                            # listed companies, such as "sec:<its CIK, ten figures>"
vehicles = ["car:ford/mondeo/2007"]      # kind:make/model/year
photos = ["Ford Mondeo Mk III"]          # categories of Wikimedia Commons
sounds = []                              # the same, and so are videos = [] and documents = []
sites = ["my-docs"]                      # files of etl/sites, each with the right its site is read by
maps = ["jezero"]                        # files of etl/maps, each a piece of a planet
apps = false                             # true: also what the apps of the folder ask for
keep_raw_days = 30                       # without it, every raw copy is kept
folder = "/full/path"                    # without it, the one HUB_DATA names
```

```sh
aqueduc check my-rates.toml      # everything wrong with it, at once; exits with 2
aqueduc preview my-rates.toml    # what it would ask for and write; asks nothing, writes nothing
aqueduc run my-rates.toml        # collects; exits with 1 when the prices gave nothing, or a list or a company has a fault
```

- **`usage`** has no default. With `company`, a source for personal use alone is refused in `prices`, and not asked when an
  app of the folder wants it. The folder must hold no personal price.
- A name this version does not know is refused. Not there yet: other stores than the folder, sources of your own.
- **`keep_raw_days`** deletes, at the end of each run of the fiche, every run of `etl/raw` older than that, whichever command
  made it. The feeds, the reports, the files and the pages stay; only `replay` needs the raw copies. A folder of `etl/raw`
  that holds anything else is left alone, and said.
- One folder takes its prices from one fiche, its accounts, its vehicles, its photos, its sounds, its videos and its documents each from one, as each feed is written
  whole. From then on `aqueduc run`, `aqueduc accounts` or `aqueduc vehicles` alone refuses there.
- **Your fiches stay with your private data, never in this repository**: `prices` names the titles you follow.
  [examples/](examples) has two to start from.

## Every day, by itself

A fiche can be collected each day by a task of Windows. Nothing sets it but you:

```sh
aqueduc schedule daily.toml                       # the plan, whether the task is there, and what the last pass said
aqueduc schedule daily.toml --at 20:00 --apply    # sets it, or changes its hour
aqueduc schedule daily.toml --remove              # takes it away; what was collected stays
aqueduc daily daily.toml                          # one pass now, the same as the task's
```

- [examples/daily.toml](examples/daily.toml) collects what the apps ask for. The fiche must name its `folder`.
- The task runs while you are signed in, without a window, and needs a network. If the computer was off at that hour, it runs
  once it is on again.
- **`etl/daily.json` says how the last pass went**: `started`, `ended`, `good`, `last_good` and `missed`, with the reason for each.
  A pass that missed something exits with 1, and keeps what the others gave.
- The task holds the path of the fiche, never a key: Stooq's key and the SEC's contact must be variables of your Windows account.
- With a price of Euronext, a day's raw copies take about 10 MB, so 3 to 4 GB a year. With
  `keep_raw_days = 30`, as in the example, about 300 MB stay.
- The task runs the Python that set it. After you move the fiche or that Python, set it again.
- Elsewhere than on Windows, `schedule` changes nothing: it gives the line to add to `crontab`.

## Accounts of listed companies

`entreprises/comptes` holds what companies listed in the United States file with the SEC: `open`, no key, no account.

```sh
export AQUEDUC_SEC_CONTACT="..."   # what the SEC may reach you by, such as a name and an address of your choice
aqueduc accounts                   # the companies the apps want; a fiche names its own in accounts
```

- **The contact is yours to choose.** The SEC asks programs to declare one. It is sent to the SEC alone, with each request,
  and written nowhere. Without it the SEC is not asked.
- A company is named by its CIK, the SEC's number, in ten figures with its zeros: `sec:<CIK>`. The
  [SEC's search](https://www.sec.gov/search-filings/cik-lookup) gives it. 100 companies at most.
- `figure` is one of: `revenue`, `gross_profit`, `operating_income`, `income_tax`, `net_income`, `eps_diluted`,
  `dividend_per_share`, `operating_cash_flow`, `capital_expenditure`, `assets`, `liabilities`, `equity`, `cash`, `long_term_debt`,
  `long_term_debt_current`, `long_term_debt_noncurrent`, `short_term_borrowings`, `shares_outstanding`.
- One record a figure, a period and a value filed, over the last five years, with its `unit`, `period_start`, `period_end`,
  `days`, `filed`, `form`, `filing` and the `concept` it was filed under. **`days` tells a quarter from a year or from the nine
  months since its start**: cash flows are filed since the start of the year alone.
  Most companies file no fourth quarter: it is the year less the nine months.
- **A revised value does not replace the former one**: it is another record, with a later `filed`. The last `filed` is today's
  value; the last one before a date is what was known then. A split of the shares revises `eps_diluted` that way.
- Nothing is computed or guessed. A figure the company does not file, or files under a name of its own, is missing (so are the
  shares of a company with several classes): free cash flow, net debt and margins are the app's to work out. A company under international rules (IFRS) has a fault.
- One small request a company tells whether it filed something new; its figures are downloaded only then. A company that
  fails keeps its last records for seven days.
- The SEC's collection of figures sometimes lacks a report. It is then read itself, on `www.sec.gov`: its figures for the company
  as a whole, not those of a branch or a subsidiary. `notes` names each one; one that cannot be read is asked again at each
  run. `notes` also says when a number has no listed title any more.
- `revenue` may change `concept` from one period to another: compare two periods of the same one.

## Characteristics of vehicles

`vehicules/fiches` holds what open sources say of a model of vehicle: `open`, no key, no account.

```sh
aqueduc vehicles    # the vehicles the apps want; a fiche names its own in vehicles
```

| Source | Which vehicles | What |
|---|---|---|
| ADEME, Car Labelling, one list a year | cars sold new in France, 2001 to 2015 (not 2002) | energy, power, gearbox, consumption, CO2; mass from 2012 |
| ADEME, Car Labelling, today's list | cars sold new in France now | the same, with displacement and empty mass |
| RDW, the Dutch register | cars, motorcycles, vans and trucks of any year | masses, displacement, cylinders, wheelbase, size, seats, top speed; a motorcycle's power |
| ASTRA, the Swiss type approvals | cars and motorcycles approved in Switzerland since 1995 | torque and power with their speeds, tyres, brakes, gears, masses, sizes, seats, top speed |
| FAA, the American civil aviation | some 390 types of aircraft, whatever the year; no helicopter | wingspan, length, height, masses at take-off and landing, approach speed, engines |
| Wikipedia, in English | cars, motorcycles, vans, trucks, bicycles, boats and trains that have a page | what the page's infobox and its table by year give: torque, power, ratios, tyres, brakes, tank, masses, sizes, sails |
| Wikipedia, in French | motorcycles that have a page | what the infobox gives: tank, torque, power, brakes, tyres, dry mass, wheelbase |

- A vehicle is named `kind:make/model/year`, or `kind:make/model/year/<power>kW` to keep one engine:
  `car:ford/mondeo/2007/96kW`, `motorcycle:suzuki/sv650s/2003`. Spaces and dashes in the source's name do not count. The
  model is its first words: `mondeo` finds « MONDEO III 5P 2000 TDCi ». A plane is named by words of its name or by its code:
  `plane:cessna/172/1975`, `plane:cessna/c172/1975`. 100 vehicles at most.
- **A sheet describes a model, never somebody's own vehicle.** No number plate is asked for, read or kept.
- One record a source and a variant, with `licence`, `url`, `make`, `model`, `year`, `variant`, `year_from`, `year_to` and its
  `values`: `name`, `value`, `unit`, `status` (`published`, or `computed` when it is worked out), and a `note` when its meaning
  needs one. From a register, `count` is how many vehicles give the value: one alone is weak evidence.
- **Values that disagree all stay**, within a source and between sources: the app shows them, and chooses. An absent value is
  left out, never guessed.
- The masses are kept apart, as they do not mean the same: `mass_dry`, `mass_empty`, `mass_ready`, `mass_running` (with a
  driver of 75 kg), `mass_most` (the most allowed), `mass_landing`. So are the cycles of consumption, in `note`.
- When fewer than five vehicles of the register are of the year, the years around are read too, up to five each way:
  `year_from` and `year_to` say so.
- **Wikipedia's values are its contributors'**, under CC BY-SA 4.0: quote the page (`url` is the revision read) and pass on what you
  make of them under the same licence. `note` keeps what the page adds: the version (« S »), « rear wheel », « to be
  checked, says the page ». A page on a family of models is read for its versions: « SV650 » for the SV650S.
- **The Swiss approvals** give one record a version, with its approvals' numbers in `variant`. `year_from` and `year_to` are the
  approval's, which may outlast the sales. The brakes are in the register's words, in French. A run that needs a kind's file reads the
  whole of it, once for all its vehicles: 350 MB for the cars, some minutes, of which only the makes wanted are kept. That is once
  a month, and the day a vehicle is added.
- The ratios and the tank come from Wikipedia alone, and few pages have them. A vehicle no source knows
  is in `unknown` in the report.

## Photos, sounds, videos and documents

A fiche names categories of [Wikimedia Commons](https://commons.wikimedia.org), by their title without `Category:`; the topic
`photos/commons` then holds one record a photo.

- `author`, `licence`, `licence_url` and `url` (its page) are what to quote wherever the photo is shown. `file` is the photo as it was
  sent, `small` a copy 1280 pixels wide at most, `sha1` the first one's digest. `description` and `taken` are as the author wrote them.
- **The photo is not downloaded**: the app that needs it takes it from `small`, slowly, and keeps the credit beside it.
- Kept: JPEG and PNG under CC BY, CC BY-SA, CC0 or in the public domain, with an author named. The others are left out.
- A category is read once a week, its first 500 files; its subcategories are not followed: name them too. For a car, take the category
  of its generation: a category named after the model alone mixes them all.
- A photo shows a car of the model, never yours. Plates and faces may be seen on it: the right to one's image is not in the licence.
- An empty category, or one that does not exist, is a fault.

Three other kinds are read the same way, from the same categories. Nothing is downloaded either:

| In a fiche | Topic | Kept | Beside the credits |
|---|---|---|---|
| `photos` | `photos/commons` | JPEG, PNG | `width`, `height`, `small` |
| `sounds` | `sons/commons` | Ogg, Opus, FLAC, WAV, MP3; no MIDI | `seconds` |
| `videos` | `videos/commons` | WebM, Ogg, MPEG | `seconds`, `width`, `height`, `still` (one image) |
| `documents` | `documents/commons` | PDF | `pages`, `width`, `height`, `still` (its first page) |

- Each record has the file's `type` and `bytes`: a video may be large, look before you take it.
- **Music has two rights**, the work's and its recording's. A sound or a video said to be in the public domain comes with a `note`
  that says so: its page tells in which country and why. Check it before you publish.
- **An app asks for categories too**, when the fiche says `apps = true`: `<app>/shared/wants/sons/commons.json`, with the topic of the
  table, holds `commons:<category>`. Spaces are written `_`, and any sign but `A-Z a-z 0-9 . / ^ - =` is `=XX`, its bytes in UTF-8:
  `commons:Pond_=28bird=29` is « Pond (bird) ». 64 signs at most after `commons:`; a longer name goes in the fiche.
  In the feed, `category` has the name in clear.

## Whole lists

An app does not ask for a list line by line: the topic is written whole, the same for every app.

| Topic | Source | What | Right of use |
|---|---|---|---|
| `dechets/sites` | ADEME, SINOE | the waste services in France: sorting, transit, landfill, incineration... | `open` |
| `dechets/chantiers` | SDES, Sitadel | building sites to come or under way: demolitions, premises from 1,000 m², housing from 10 homes | `open` |
| `dechets/entreprises` | Insee, company search | companies that collect, treat, recover or demolish, with their place | `open` |
| `dechets/installations` | Géorisques | classified installations for waste, with their authorised volumes | `open` |
| `dechets/marches` | Ministry of the economy | public contracts awarded for demolition and shell works, with the company that won | `open` |
| `transport/entreprises` | Ministry of transport | road haulage companies, with their copies of licence | `open` |

```sh
aqueduc lists                  # every topic; or name them: aqueduc lists dechets/sites
```

- A list is downloaded only when its publisher changed it, or once a week when its publisher does not say
  (`dechets/entreprises`, `dechets/installations`, `transport/entreprises`): run it once a day. The first run of a week takes about ten minutes. The report says `new`, the edition and the rows.
- A source that fails, or answers with less than 70 % of the rows it had, leaves its last rows for seven days, then none: the
  app collects itself again. The command exits with 1 when a list has a fault.
- `dechets/chantiers` holds the permits of companies and public bodies alone, granted or begun for less than a year, neither
  cancelled nor finished. `size` is in m² for premises, in homes for housing.
- `dechets/sites` keeps the closed services, with their date (`closed`), and the publisher's own `kind`. `position_score` is its
  confidence in the place, from 0 to 1. The app chooses what it shows.
- The permits have no position: the app finds it from the address and the `commune` (INSEE code).
- **Persons are left out before anything is written**, raw copies included: directors, transport managers, sole traders. An
  installation keeps its name when it says that it is a company's or a public body's, when its number is a public body's, or
  when the lists of companies in place hold it; the others, one in three, keep their place and volumes, without their name,
  SIRET number and address. `cleaned` marks these copies in the run's index.
- `dechets/marches` holds the contracts awarded for less than six months and not over, one record a winner. `kind` is
  `demolition` or `shell`, read in the contract's code, then in the words of its lot. `amount` is the most that may be
  spent, often over several years, and none when the list gives several. The place is a postcode, a commune or, for two in
  five, only a `department`. The name comes from the company search, asked once a month for each winner: a first run takes
  about a quarter of an hour, the next ones a minute. The buyers publish late, by weeks for some.
- `no_prospecting` in `dechets/entreprises` and `dechets/marches`: the company refuses that its data serve commercial prospecting. An app that
  finds customers leaves it out.
- `community_copies` counts every vehicle; those of 3.5 t or less are in `community_copies_light`.
- Two permits may bear one number: the second is `...-2`.
- The raw copies take about 75 MB for each month's permits and 8 MB each time the sites change, and 20 MB a week for the three
  weekly lists.

## Pieces of a planet

A map of a planet is a file of several gigabytes. `aqueduc maps` reads only the parts of it that a piece needs, and gives its
relief and its picture at their true size.

```sh
cp examples/maps/jezero.toml "$HUB_DATA/etl/maps/"    # one square kilometre of Mars, and 16 km around it
aqueduc maps                                         # every file of etl/maps; or name them: aqueduc maps jezero
```

- `etl/shared/<usage>/cartes/<name>/` then holds `carte.json` (what was asked, the source, its terms, the edition of each file, the
  lowest and highest points, the SHA-256 of each piece) and one relief and its images for each square.
- **Relief** (`.f32`): heights in metres, 32-bit little-endian numbers, row by row from the north-west corner, `side` by `side`.
  Between the measures of the map, the four nearest are weighed. **Picture** (`.png`): in grey, the nearest dot of the map.
- **Metres are metres on the ground**: these maps stretch the east-west distances away from the equator, and it is undone here.
  A step finer than the map adds no detail.
- The maps read are GeoTIFFs of one band, on an equirectangular grid, uncompressed or deflate, at an https address that serves
  parts of a file. Any other says why it is refused.
- Nothing is read again until the publisher changes a file or you change what you ask. A piece with a hole, or one that fails,
  leaves the former one in place; a square that says `holes = true` keeps its holes, as NaN in the relief and black in the picture. `max_mb` limits what is read of each file.
- **In a fiche**, `maps = ["jezero"]` has them read by `aqueduc run` and `aqueduc daily` too, before the sites. A `company` fiche
  refuses a `personal` map. A map with a fault leaves the others.
- A replay does not cover the maps.

## The pages of a site

Aqueduc can read a site page by page and take values out of its pages. **A site is refused unless it has a file** in
`etl/sites/` of the common folder, and none is there at first. The file says by what right the site is read:

| `basis.kind` | What the file must hold |
|---|---|
| `open-licence` | the licence, the page that states it and the day it was read |
| `own-content` | what of yours it is |
| `agreement` | who gave it, when, until when, its limits, and the path of the written document: without the document, nothing is asked |

```sh
aqueduc site list               # the sites, by what right, until when, and what is wrong in a file
aqueduc site preview my-docs    # what a run would read, at most, and write; asks nothing, writes nothing
aqueduc site run my-docs        # one reading; exits with 1 when it stopped before its end
```

[examples/sites/](examples/sites) has two files to start from. These files stay with your private data, never in this repository.

- **What the site says to programs comes first**, at each run: `robots.txt` (RFC 9309), and the reservations on text and data mining
  ([TDMRep](https://www.w3.org/community/reports/tdmrep/CG-FINAL-tdmrep-20240510/), `Content-Signal`, `Content-Usage`, `noai`). When its
  rules cannot be read, nothing else is asked. Only an agreement that covers mining (`mining = true`) lifts a reservation; nothing lifts
  `robots.txt`.
- It says its own name (`aqueduc/<version>`, and your `contact` if you set one). One request at a time, 5 seconds apart, 2 at the least.
- **A refusal is never gone round**: no account, cookie, form, other address or other name. On a 401, 402, 403, 407, 418, 429, 451, 503 or
  a challenge, the run ends and the site is left alone for the time it says, a day at least.
- Only the address and the paths of the file are read, a redirection included. An address with a query is left out unless
  `queries = true`. A page marked `noindex`, `noarchive` or not free to read is not kept.
- A page is asked for again after `refresh_days` (7), and downloaded only if it changed. A run that reaches `max_pages` is taken up
  by the next.
- `[fields]` and `[rows]` take values out of HTML pages with a small part of CSS: `table.specs tr`, `#main h1`, `a[rel=license]`,
  `td:nth-child(2)`, and a last `@href` for an attribute. What is not found is `null`, never guessed. A PDF is kept as it is.
- The feed `web/<name>` has one record a page: `url`, `type`, `sha256`, `size`, `title`, `fields`, `rows`, and the basis
  (`basis`, `source`, `licence`, `until`, `conditions`). The page itself is `etl/files/<open or personal>/<sha256>`.
- A page that is gone, or refused since, leaves the feed. After `until`, the next run asks nothing and empties the feed. The kept
  files are never deleted by Aqueduc: when an agreement asks for it, delete them yourself.
- `etl/web/<name>/log.jsonl` holds each request, its answer and the basis of the run, with the SHA-256 of the agreement.
- Pages may name persons: keep only those you have a reason to keep. Run one reading of a site at a time.

**In a fiche**, `sites = ["my-docs"]` has them read by `aqueduc run` and `aqueduc daily` too, after all the rest and within one hour
in all: the next pass goes on where it stopped. A `company` fiche refuses a `personal` site. A site with a fault leaves the others.

A site that needs a script to show its text, or a key, is not read.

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
| `<app>/shared/wants/entreprises/comptes.json` | the app: companies, `sec:<CIK>` |
| `etl/shared/open/entreprises/comptes.json` | Aqueduc: the companies' accounts |
| `<app>/shared/wants/vehicules/fiches.json` | the app: vehicles, `kind:make/model/year` |
| `etl/shared/open/vehicules/fiches.json` | Aqueduc: the vehicles' characteristics |
| `etl/shared/personal/marche/cours.json` | Aqueduc: what is for its owner's personal use |
| `etl/shared/open/dechets/*.json` | Aqueduc: the whole lists, one file a topic |
| `etl/fiche.json` | Aqueduc: the name of the fiche that collects this folder's prices, its accounts, its vehicles, its photos, its sounds, its videos and its documents |
| `etl/daily.json` | Aqueduc: the report of the last daily pass |
| `etl/accounts.json` | Aqueduc: each company's last filing and when it was last checked |
| `etl/vehicles.json` | Aqueduc: each vehicle's edition in each source and when it was last checked |
| `<app>/shared/wants/<photos, sons, videos or documents>/commons.json` | the app: categories, `commons:<category>` |
| `etl/shared/open/<photos, sons, videos or documents>/commons.json` | Aqueduc: the files' authors, licences and addresses |
| `etl/photos.json`, `sounds.json`, `videos.json`, `documents.json` | Aqueduc: each category's edition and when it was last checked |
| `etl/lists.json` | Aqueduc: each list's edition and when it was last checked |
| `etl/sites/<name>.toml` | you: the sites that may be read, and by what right |
| `etl/shared/<open or personal>/web/<name>.json` | Aqueduc: the pages kept of a site |
| `etl/web/<name>/` | Aqueduc: the log of what was asked, and what is known of each page |
| `etl/files/` | Aqueduc: the requests, their `.torrent` files, and what was filed (`open/`, `personal/`, `quarantine/`), the pages of sites included |
| `etl/raw/<run>/` | Aqueduc: each answer as it came, its SHA-256, and the references of the run |

The feeds are the hub kit's format 1. `etl` is the role: the project's name does not enter the format.

- A price has the date it is of (`event_time`) and the time it was read (`available_time`). A day still trading is not a close.
- A price source that fails leaves its last prices in the feed for seven days, with their own date.
- A record of one right of use is refused in the other's file. **A company is given the `open` folder alone.**
- The raw copies are never deleted by Aqueduc, unless a fiche says [how long to keep them](#a-fiche).
- The pages of a site have no raw copy beside the file kept: `replay` does not read them.

## What never enters the repository

Keys, settings, wants and data never enter it: they live in the environment and
in the common folder. A key, or the contact given to the SEC, is sent to its source and written nowhere, errors included; a test checks it. The tests use
invented data and no network.

```sh
pip install -e ".[dev]" && ruff check . && pytest --cov=aqueduc
```

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md): free for any noncommercial purpose. A paid use needs a commercial licence first
([NOTICE](NOTICE)); the apps that have one are in [COMMERCIAL-USE.md](COMMERCIAL-USE.md). It covers the code; the data keep the terms of their sources ([docs/sources.md](docs/sources.md)).
