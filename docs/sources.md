# The sources and their right of use

A source enters with its terms, the date they were read, and one right of use. When the terms are unknown or doubtful, it is
`personal`. This is a reading of public terms, not legal advice.

## At a glance

| | ECB | Binance | Euronext | Stooq |
|---|---|---|---|---|
| Right of use | `open` | `personal` | `personal` | `personal` |
| The person, for their own use | yes | yes | yes | yes, with their own key |
| An app given free of charge, each person's copy asking the source itself | yes | for personal, non-commercial use | yes, for personal use | each with their own key |
| Prices passed on to someone else (a server, a shared file, a public page) | yes, source quoted | no | not here: the terms are unclear | no: terms unknown |
| A paid app, or a company's use | yes, source quoted | no: written licence first | not here: agreement as soon as there is a fee or a gain | no: terms unknown |
| To show | « Source: ECB statistics » | Binance, and the pair | Euronext, and the price's date | Stooq, and the price's date |
| Key, account | none | none | none | free key |

Three rules follow for an app that carries the readers:

- It asks the sources **from the person's own computer**. A server that asks once and serves everyone passes the data on.
- It asks with `personal=True` only when the person who runs it uses the prices for themselves. A company's copy asks with
  `personal=False`.
- It shows the record's `source` and `event_time` beside the price, and ships no price: not in its tests, its examples or its
  installer.

Aqueduc's own licence comes on top: noncommercial use only, whatever the source allows ([LICENSE.md](../LICENSE.md)), save for
the apps listed in [COMMERCIAL-USE.md](../COMMERCIAL-USE.md).

## European Central Bank: `open`

- **What:** euro reference rates (CHF, DKK, GBP, JPY, USD), from its data portal (`data-api.ecb.europa.eu`).
- **Terms:** its [policy on the reuse of its statistics](https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html),
  read on 2026-12-26.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the source is quoted and the statistics are not modified. A converted amount is the app's own figure: it is not
  shown as an ECB statistic. The policy does not cover third parties' data; these rates are the ECB's own.
- **In the feed:** `source` is « BCE, taux de référence ».

## Binance: `personal`

- **What:** the last trade of a pair, from its [market data only address](https://developers.binance.com/docs/binance-spot-api-docs/faqs/market_data_only)
  (`data-api.binance.vision`).
- **Terms:** the [Binance Vision terms](https://data.binance.vision/Binance_Vision-Terms_of_Use.pdf), version 1.1 of
  2026-12-21, read on 2026-12-26.
- **Allowed:** non-commercial use under CC BY-NC-SA 4.0, and personal trading on one's own account; keeping a copy for that use.
- **Not allowed:** a commercial product or service, hosting or passing on the data or a feed made from them, use for a third
  party, going around the rate limits. A commercial use needs a written licence from Binance.
- **Doubt:** the terms speak of the published datasets « and associated endpoints » and do not name the live address. It is held
  to the same limits.
- The price is in the pair's own quote: `USDT` is not `USD`. Ask `binance:BTC/EUR` for euros.

## Euronext: `personal`

- **What:** the [trades it publishes](https://marketdata.euronext.com/data-reporting-service/trades-file) free of charge, fifteen
  minutes late, as European law asks (article 13 of MiFIR): one file a city and a kind of title.
- **Terms:** its [terms for delayed data](https://www.euronext.com/sites/default/files/stld/terms_and_conditions_for_delayed_data.pdf),
  marked 2019, read on 2026-12-26. Each file repeats that using it is accepting them.
- **Allowed:** use, without restriction other than on distribution.
- **Conditions of a distribution:** Euronext named as the source, with its notice (« © year Euronext N.V. All Rights
  Reserved », then the text of clause 5). A fee, even a general one for the service, or any commercial benefit needs an agreement
  with Euronext first.
- **Doubt:** the notice itself says the data may not be passed on unless Euronext authorises it, and the terms say nothing of a
  program that downloads. Held `personal`: not passed on, even free of charge, until someone decides what a company may do.
- Read for Paris, Amsterdam, Brussels and Lisbon, as `euronext:PAR.<ISIN>`. The close is worked out here: the last ordinary
  trade of the order book, the closing auction's when there was one. A title without a trade in two trading days has none, and
  a fund that trades little may close away from its last quote.
- Aqueduc's own runs keep each day's files whole with the raw copies: about 6 MB for Paris, 3 MB for Amsterdam. An app that
  carries the readers keeps only the closes it asked for.

## Stooq: `personal`

- **What:** daily closes as CSV (`stooq.com/q/d/l/`), with a free key asked for on its site since March 2026, behind a CAPTCHA: the
  person gets it themselves, Aqueduc never goes around it.
- **Terms:** its own could not be read on 2026-12-26; [a directory of APIs](https://apis.io/apis/stooq/stooq-q-api/) says free for
  non-commercial use, with a daily quota. A spent quota stops the source until the next run.
- **Conditions kept here:** one person, one key, their own use. The key is never shipped with an app.
- London is not read: its titles are quoted in pence or in pounds. Paris is not among the markets known here.

## ADEME, SINOE: `open`

- **What:** the [waste services open in France](https://data.ademe.fr/datasets/ser-001-services-ouverts), from its open data portal.
- **Terms:** Licence Ouverte (Etalab), as the list's own page says, read on 2026-12-28.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the source and the date of the data are quoted: « ADEME, SINOE » and `event_time`.
- Only the columns named in the code are asked for. The phone numbers are those the service publishes.

## Sitadel: `open`

- **What:** the State's [lists of planning permits](https://www.data.gouv.fr/datasets/liste-des-permis-de-construire-et-autres-autorisations-durbanisme)
  (SDES): demolitions, premises, housing. A new edition each month.
- **Terms:** Licence Ouverte (Etalab), as the list's page says, read on 2026-12-28.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the source and the date of the data are quoted: « SDES, Sitadel » and the edition, in `record_id`.
- **People:** the lists name companies and public bodies, not persons. A permit without a company number is left out of the feed.
  The raw copy holds its address, as published, without a name.

## Company search: `open`

- **What:** the companies of four waste trades (NAF 38.11Z, 38.21Z, 38.32Z, 43.11Z), from the State's
  [company search](https://www.data.gouv.fr/dataservices/api-recherche-dentreprises), 7 requests a second at most.
- **Terms:** Licence Ouverte 2.0 for the [Sirene register](https://www.data.gouv.fr/datasets/base-sirene-des-entreprises-et-de-leurs-etablissements-siren-siret)
  and for the [extract of the same service](https://www.data.gouv.fr/datasets/667ebdd4547ab9bd6e4682d3), read on 2026-12-28.
- **Allowed:** free reuse, commercial or not. **Conditions:** source and date quoted (`source`, `event_time`).
- **Doubt:** the search's own page states no licence for its answers.
- **People:** asked without directors; sole traders and those who refused to be given out are left out. A company that refuses
  prospecting (Code de commerce, article R.123-320) is marked `no_prospecting`.

## Géorisques: `open`

- **What:** the [classified installations](https://www.georisques.gouv.fr/doc-api) under the headings on waste.
- **Terms:** Licence Ouverte, says its [legal notice](https://www.georisques.gouv.fr/mentions-legales), read on 2026-12-28.
- **Allowed:** free reuse, commercial or not. **Conditions:** source and date quoted (`source`, `event_time`: the record's own).
  Data marked as a third party's need its owner's leave; none is marked in the columns read.
- **People:** some installations are run by a person, and nothing says which. A name is kept when it shows a company
  or a public body, or when its number is a public body's (it begins with 1 or 2). When the number is in the lists of
  companies below or above, which hold no sole trader, the name written there is given. Otherwise the name, the SIRET number
  and the address are left out. The place stays.

## Awarded public contracts: `open`

- **What:** the ministry of the economy's [list of awarded contracts](https://data.economie.gouv.fr/explore/dataset/decp-2022-marches-valides/),
  works alone, and of these demolition and shell works.
- **Terms:** Licence Ouverte 2.0, as the list's own page says, read on 2026-12-28.
- **Allowed:** free reuse, commercial or not. **Conditions:** source and date quoted (`source`, `event_time`: the day of the award).
- **People:** the list gives a winner by its number alone. The company search (above) says who it is; sole traders and those who
  refused to be given out are left out of the feed. The raw copy holds their number, without a name. Words that seem to name a
  person, or hold a phone number or an address of e-mail, are left out.
- **Not taken:** the [BOAMP](https://www.data.gouv.fr/datasets/boamp) (Licence Ouverte), which announces contracts to come and
  publishes results. The winners are already in the list above, by their number, and its publisher warns that the notices may
  hold personal data.

## Register of road haulage: `open`

- **What:** the [national list](https://www.ecologie.gouv.fr/politiques-publiques/liste-entreprises-inscrites-registre-electronique-national-entreprises)
  of haulage companies, updated on Mondays and Thursdays.
- **Terms:** Licence Ouverte 2.0, says the ministry's [legal notice](https://www.ecologie.gouv.fr/mentions-legales), read on
  2026-12-28. **Doubt:** the file is on another of the State's sites, which states none.
- **Allowed:** free reuse, commercial or not. **Conditions:** source and date quoted (`source`, `event_time`: the file's own).
- **People:** the transport manager's name is taken out. A legal form that is not known to be a company's is left out.

## SEC, EDGAR: `open`

- **What:** the figures that companies listed in the United States file in their annual and quarterly reports, from the SEC's
  [data addresses](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) (`data.sec.gov`), and from the
  report itself (`www.sec.gov/Archives`) when they lack it.
- **Terms:** its [notice on reuse](https://www.sec.gov/about/privacy-information) and its
  [questions for developers](https://www.sec.gov/about/webmaster-frequently-asked-questions), read on 2026-12-28: EDGAR's public
  filings « are free to access and reuse ».
- **Allowed:** free reuse, commercial or not. The SEC appreciates being quoted (`source`).
- **Conditions of access:** ten requests a second at most (five here), and a program that declares itself. The contact is the
  user's own choice, in `AQUEDUC_SEC_CONTACT`: the SEC is not asked without it. A redirection is not followed with it.
- **Limits:** the companies' own figures as filed, not checked by the SEC nor here. US accounting rules alone.
- **People:** none in what is read. The company's address and telephone, in the same answer, are not kept.

## ADEME, Car Labelling: `open`

- **What:** the cars sold new in France, with their energy, power, consumption and CO2: the
  [yearly lists](https://www.data.gouv.fr/datasets/53ba4c07a3a729219b7bead3), 2001 to 2015, and
  [today's list](https://data.ademe.fr/datasets/ademe-car-labelling).
- **Terms:** Licence Ouverte, as both pages say, read on 2026-12-28.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the source and the date of its last update are quoted (`source`, `event_time`).
- **Limits:** the list of 2002 is in an archive Python does not open, and is not read. Until 2015 consumption follows the
  former European cycle, now the world cycle: the two are not compared. The power of a hybrid is its combustion engine's.

## RDW, Dutch register of vehicles: `open`

- **What:** the characteristics registered for vehicles in the Netherlands, from its
  [open data](https://opendata.rdw.nl/d/m9d7-ebf2) (`opendata.rdw.nl`).
- **Terms:** « Public Domain », as the dataset itself says, read on 2026-12-28.
- **Allowed:** free reuse, commercial or not.
- **Conditions of access:** one request a second at most, as its `robots.txt` asks. The answer is read once a month.
- **People:** the register has one line a vehicle, with its plate. Aqueduc asks for counts by model alone: no line of one
  vehicle, no plate, no date of a sale. A rare model may be counted once.
- **Limits:** typed by hand over decades: a name has several spellings, and a value may be a slip. What fewer than one in twenty
  give is left out. The mass in running order is worked out by the register from the empty one. The power is not in this
  dataset: it is worked out from a ratio with two decimals, within 1 kW for a motorcycle, and not given for a car.

## ASTRA, Swiss type approvals: `open`

- **What:** what makers declared of each version of a car or a motorcycle approved in Switzerland since 1995, from the
  [open files](https://opendata.astra.admin.ch/ivzod/4000-Typengenehmigungen_TAS/4300-Datensaetze/) of the federal roads office.
- **Terms:** the office lists these files as « frei verfügbar (OGD) » in its overview of vehicle data. Open government data may be
  reused freely, free of charge, but for a duty by law to cite the source (federal law EMBAG, art. 10, par. 4). Read on 2026-12-29.
- **Allowed:** free reuse, commercial or not. Cite ASTRA.
- **Conditions of access:** none said. The files are written once a month and read once a month: 350 MB for the cars, 12 MB for the
  motorcycles. They are read as they come, and only the lines of the makes wanted are kept.
- **People:** none. A line is a version of a model: no owner, no plate, no vehicle.
- **Limits:** an approval may run for years after the last sale: `year_from` and `year_to` are the approval's. The office is not
  bound to check the data it opens. Not there: the tank, the discs' size, the older vehicles (their approvals are pictures, or a file apart).

## The sites a person lists

`aqueduc site` reads no site of its own accord: this repository names none. Whoever runs it writes the site's file, with the
right it is read by, and answers for it. A page that is on the web is not free to copy for that reason: without a licence, an
agreement or being its author, there is no right, and no file. A commercial use needs a basis that allows it.

## FAA, Aircraft Characteristics Database: `open`

- **What:** the dimensions, masses and approach speed of the types of aircraft that fly in the United States, from its
  [workbook](https://www.faa.gov/airports/engineering/aircraft_char_database) (`www.faa.gov`).
- **Terms:** the page states none of its own, read on 2026-12-28. The list is a work of the United States government, which
  American law leaves without copyright (17 U.S.C. § 105).
- **Allowed:** free reuse, commercial or not. The source is quoted.
- **Conditions of access:** its `robots.txt` leaves the page open. One download a run.
- **Limits:** a type covers all its versions and years, so `year_from` and `year_to` are empty. The figures come from the makers'
  manuals, and serve to plan airports, not to fly. The column of names taken from another body's list is not read. Feet,
  pounds and knots are converted.

## Wikipedia, in English and in French: `open`

- **What:** the infobox and the table by year of the English page on a model, and the infobox of the French page on a motorcycle,
  through its [API](https://www.mediawiki.org/wiki/API:Main_page) (`en.wikipedia.org`, `fr.wikipedia.org`), made for programs.
- **Terms:** its texts are under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), read on 2026-12-29.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the page is quoted (`url` names the revision), a change is said (`note` says a conversion), and what is made of
  the texts is shared under the same licence.
- **Conditions of access:** one request a vehicle, a language and a month, five seconds apart, and no other as soon as one is
  refused, in either language. It
  refuses programs that share an address with many others, such as a cloud's: run it from your own computer.
- **Limits:** anyone may write there. A value may be wrong, or of another country's version. A table is read only when its columns
  are years; other tables and the text are not. The French infoboxes give bare figures: the power is read in French horsepower, and
  the torque in Nm or m·kg, whichever agrees with the power; when neither does, it is left out.

## Wikimedia Commons: `open`

- **What:** the photos, sounds, videos and PDF of a category, through its [API](https://www.mediawiki.org/wiki/API:Main_page) (`commons.wikimedia.org`), made for
  programs: author, licence, size and addresses. The files themselves are not downloaded.
- **Terms:** each file has its own licence, and Commons takes only those that allow any use
  ([its rule](https://commons.wikimedia.org/wiki/Commons:Licensing)). Aqueduc keeps CC BY, CC BY-SA, CC0 and the public domain.
- **Allowed:** free reuse, commercial or not.
- **Conditions:** the author, the licence and a link are quoted with the file, a change is said, and what is made from a file under
  CC BY-SA is shared under the same licence. The author's name is kept for that alone.
- **Conditions of access:** one request for 50 files, five seconds apart, once a week a category, and no other in a category once one is
  refused.
- **Music and films:** the work and its recording each have their own rights. In France a published recording is protected for
  [70 years](https://cms.law/en/fra/legal-updates/la-france-allonge-la-duree-de-protection-des-droits-voisins-dans-le-secteur-de-la-musique)
  (read on 2026-12-30). A recording in the public domain in one country may not be in another: the record says to check.
- **Limits:** anyone may send a file and file it in a category: its subject, year and place are what the author says. The licence does not
  cover the marks, the persons and the works that are seen on it.

## Not used, for sounds and videos

Read on 2026-12-30:

- YouTube: [its terms](https://www.youtube.com/static?gl=FR&template=terms) forbid downloading and automated access without its permission.
- Freesound: [its interface for programs](https://freesound.org/docs/api/terms_of_use.html) is free for non-commercial purposes only.

## Not found

For vehicles, on 2026-12-28:

- Wikidata (CC0): it holds few characteristics of vehicles, and refused the requests of a shared address. Not read.
- Boats: public registers count them by size, not by model. The list of models found asks for a key and terms of its own.
- A free list of motorcycles on GitHub does not say where its figures come from. Not read.
- Makers' sites, manuals and sites of technical sheets: not read. Each needs a licence or an agreement first.
- The European list of new cars' CO2 and the American catalogues (fuel economy, vehicle numbers): not tried yet.

On 2026-12-26:

- Frankfurt: Deutsche Börse publishes the same kind of files, but its server's `robots.txt` refuses every program. Not read.
- Zurich, Copenhagen: no free official source found that a program may read.
- Tiingo's free plan forbids keeping its data, which the feed does. Not used.
- A source of closes whose terms clearly allow a company's use: none found.

## USGS Astrogeology, Mars 2020 maps of Jezero crater: `open`

- **What:** the [relief](https://astrogeology.usgs.gov/search/map/mars_2020_terrain_relative_navigation_hirise_dtm_mosaic), one
  metre a pixel, and the [picture](https://astrogeology.usgs.gov/search/map/Mars/Mars2020/JEZ_hirise_soc_006_orthoMosaic_25cm_Eqc_latTs0_lon0_first),
  25 cm a pixel, made from the images of HiRISE for the landing of Perseverance.
- **Terms:** those two pages, read on 2026-12-29: access constraints « None », use constraints « Please cite authors ». They
  name no licence.
- **To show:** « NASA/JPL/University of Arizona/USGS », and the works the pages cite: Fergason et al. (2020), LPSC 51;
  McEwen et al. (2007), JGR 112, E05S04.
- **In the feed:** pieces of the maps, resampled: `carte.json` says from which file and at which step.
