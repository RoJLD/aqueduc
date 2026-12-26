# The sources and their right of use

A source enters with its terms, the date they were read, and one right of use. When the terms are unknown or doubtful, it is
`personal`.

## European Central Bank: `open`

- Euro reference rates, from its data portal (`data-api.ecb.europa.eu`).
- Terms: the [disclaimer on the reuse of its statistics](https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html),
  read on 2026-12-26: free reuse, commercial or not, if the source is quoted and the figures are not modified. The feed names it
  « BCE, taux de référence » in `source`.

## Binance: `personal`

- [Market data only addresses](https://developers.binance.com/docs/binance-spot-api-docs/faqs/market_data_only)
  (`data-api.binance.vision`): no key, no account.
- Terms: the [Binance Vision terms of use](https://data.binance.vision/Binance_Vision-Terms_of_Use.pdf), read on 2026-12-26.
  Personal trading on one's own account and non-commercial use are allowed; a commercial product, or use for a third party,
  needs a written licence. They speak of the published datasets; the live address is held to the same limit.
- The price is in the pair's own quote: `USDT` is not `USD`.

## Euronext: `personal`

- The [trades it publishes](https://marketdata.euronext.com/data-reporting-service/trades-file) free of charge, fifteen minutes
  late, as European law asks (article 13 of MiFIR): one file a city and a kind of title, no key, no account.
- Terms: its [terms for delayed data](https://www.euronext.com/sites/default/files/stld/terms_and_conditions_for_delayed_data.pdf),
  read on 2026-12-26: no restriction on use, except distribution: Euronext quoted with its notice, and an agreement as soon as a
  fee or a commercial benefit comes with it. They say nothing of a program that downloads. Held `personal` until someone decides
  what a company may do with it.
- Read for Paris, Amsterdam, Brussels and Lisbon, as `euronext:PAR.<ISIN>`. The close is worked out here: the last ordinary
  trade of the order book, the closing auction's when there was one. A title without a trade in two trading days has none, and
  a fund that trades little may close away from its last quote.
- Each day's files are kept whole with the raw copies: about 6 MB for Paris, 3 MB for Amsterdam.

## Stooq: `personal`

- Daily closes as CSV (`stooq.com/q/d/l/`), with a free key asked for on its site since March 2026, behind a CAPTCHA: the person
  gets it themselves, Aqueduc never goes around it.
- Terms: its own could not be read on 2026-12-26; [a directory of APIs](https://apis.io/apis/stooq/stooq-q-api/) says free for
  non-commercial use, with a daily quota. A spent quota stops the source until the next run.
- London is not read: its titles are quoted in pence or in pounds. Paris is not among the markets known here.

## Not found

On 2026-12-26:

- Frankfurt: Deutsche Börse publishes the same kind of files, but its server's `robots.txt` refuses every program. Not read.
- Zurich, Copenhagen: no free official source found that a program may read.
- Tiingo's free plan forbids keeping its data, which the feed does. Not used.
- A source of closes whose terms clearly allow a company's use: none found.
