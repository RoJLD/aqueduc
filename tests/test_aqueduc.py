"""Aqueduc, on invented answers: no test reaches the network."""

import datetime as dt
import gzip
import io
import json
import os
import urllib.error
import zipfile

import pytest

from aqueduc import cli, feed, raw
from aqueduc.run import run

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)  # a Saturday
KEY = "s3cret-key"
ECB = ("KEY,CURRENCY,TIME_PERIOD,OBS_VALUE\nx,USD,2026-12-03,1.08\nx,USD,2026-12-04,1.09\nx,CHF,2026-12-04,0.93\n"
       "x,GBP,2026-12-04,0.85\nx,JPY,2026-12-04,160.5\nx,DKK,2026-12-04,7.46\n")
CLOSES = "Date,Open,High,Low,Close,Volume\n2026-12-03,1,1,1,209,10\n2026-12-04,1,1,1,210.5,10\n"
FEED = "etl/shared/{}/marche/cours.json"


def ticker(symbol="BTCUSDT", price="60000.10", at=NOW):
    return json.dumps({"symbol": symbol, "lastPrice": price, "closeTime": int(at.timestamp() * 1000)})


class Web:
    """The sources' answers by a piece of their address; an exception is raised."""

    def __init__(self, **answers):
        self.answers = {"ecb.europa.eu": ECB, "binance": ticker(), "stooq": CLOSES, **answers}
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        said = next(v for k, v in self.answers.items() if k in url)
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, bytes) else said.encode()


def want(root, app, refs, **over):
    path = root / app / "shared" / "wants" / "marche" / "cours.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"v": 1, "app": app, "topic": "marche/cours", "refs": refs, **over}), encoding="utf-8")


def live(root, web, now=NOW, waits=None):
    return raw.Live(root, now, get=web, clock=lambda: now, sleep=(waits if waits is not None else []).append)


def go(root, web, now=NOW, env=None):
    return run(root, live(root, web, now), now, {"AQUEDUC_STOOQ_KEY": KEY} if env is None else env)


def read(root, usage):
    return {r["ref"]: r for r in json.loads((root / FEED.format(usage)).read_text(encoding="utf-8"))["records"]}


def test_each_app_s_wants_are_collected_in_the_feed_of_their_right_of_use(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US", "binance:BTC/USDT"])
    want(tmp_path, "pond", ["stooq:AAPL.US"])
    web = Web()
    report = go(tmp_path, web)
    assert report["faults"] == {} and report["wanted"] == 2
    assert report["feeds"] == {"open": {"collected": 5, "kept": 0}, "personal": {"collected": 2, "kept": 0}}
    assert len(web.urls) == 3
    assert read(tmp_path, "open")["ecb:EUR/USD"] == {
        "record_id": "ecb:EUR/USD@2026-12-04T15:00:00Z", "entity_id": "ecb:EUR/USD",
        "source_family": "F09.fx_reference",
        "event_time": "2026-12-04T15:00:00Z", "available_time": "2026-12-05T06:00:00Z",
        "source": "BCE, taux de référence",
        "usage": "open", "ref": "ecb:EUR/USD", "price": 1.09, "currency": "USD"}
    personal = read(tmp_path, "personal")
    close = personal["stooq:AAPL.US"]
    assert (close["price"], close["event_time"]) == (210.5, "2026-12-04T21:00:00Z")
    assert (personal["binance:BTC/USDT"]["price"], personal["binance:BTC/USDT"]["currency"]) == (60000.1, "USDT")
    top = json.loads((tmp_path / FEED.format("personal")).read_text(encoding="utf-8"))
    assert {k: top[k] for k in ("v", "topic", "owner", "usage", "written_at")} == {
        "v": 1, "topic": "marche/cours", "owner": "etl", "usage": "personal", "written_at": "2026-12-05T06:00:00Z"}


def test_the_key_is_sent_and_kept_nowhere(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    web = Web()
    go(tmp_path, web)
    assert any(KEY in u for u in web.urls)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]


def test_an_answer_that_repeats_the_key_is_not_kept(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    report = go(tmp_path, Web(stooq=f"bad key {KEY}"))
    assert "repeats the key" in report["faults"]["stooq:AAPL.US"] and KEY not in json.dumps(report)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]


def test_without_a_key_stooq_is_not_asked(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    web = Web()
    assert go(tmp_path, web, env={})["faults"] == {"stooq:AAPL.US": "AQUEDUC_STOOQ_KEY is not set"}
    assert not [u for u in web.urls if "stooq" in u]


def test_a_day_still_trading_is_not_a_close(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    go(tmp_path, Web(), now=dt.datetime(2026, 12, 4, 18, 0, tzinfo=dt.UTC))
    assert read(tmp_path, "personal")["stooq:AAPL.US"]["price"] == 209


@pytest.mark.parametrize("said", [raw.FetchError("stooq.com: HTTP 429", stop=True), "Exceeded the daily hits limit"])
def test_a_spent_quota_stops_the_source_and_leaves_the_others(tmp_path, said):
    want(tmp_path, "garden", ["stooq:A.US", "stooq:B.US", "binance:BTC/USDT"])
    web = Web(stooq=said)
    report = go(tmp_path, web)
    assert set(report["faults"]) == {"stooq:A.US", "stooq:B.US"} and len([u for u in web.urls if "stooq" in u]) == 1
    assert list(read(tmp_path, "personal")) == ["binance:BTC/USDT"]


@pytest.mark.parametrize("ref", ["stooq:VOD.UK", "stooq:AAPL", "binance:BTCUSDT", "other:X"])
def test_a_reference_no_source_serves_is_said(tmp_path, ref):
    want(tmp_path, "garden", [ref])
    assert list(go(tmp_path, Web())["faults"]) == [ref]


@pytest.mark.parametrize("bad", ["", "{", "[]", "{}", ticker(price="0"), ticker(price="NaN"), ticker("ETHUSDT")])
def test_an_answer_that_is_not_a_price_is_left_out(tmp_path, bad):
    want(tmp_path, "garden", ["binance:BTC/USDT"])
    assert "no usable price" in go(tmp_path, Web(binance=bad))["faults"]["binance:BTC/USDT"]


@pytest.mark.parametrize("bad", ["", "<html>", "Date,Close\nx,1\n", "Date,Close\n2026-12-04,N/D\n", "No data"])
def test_an_answer_that_is_not_a_close_is_left_out(tmp_path, bad):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    assert "no usable close" in go(tmp_path, Web(stooq=bad))["faults"]["stooq:AAPL.US"]


def test_a_missing_rate_leaves_the_others(tmp_path):
    report = go(tmp_path, Web(**{"ecb.europa.eu": ECB.replace("x,CHF,2026-12-04,0.93\n", "")}))
    assert list(report["faults"]) == ["ecb:EUR/CHF"] and len(read(tmp_path, "open")) == 4


def test_a_source_that_fails_keeps_its_last_prices_a_week_with_their_own_date(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    go(tmp_path, Web())
    down = Web(stooq=raw.FetchError("down"), **{"ecb.europa.eu": raw.FetchError("down")})
    report = go(tmp_path, down, now=NOW + dt.timedelta(days=3))
    assert report["feeds"] == {"open": {"collected": 0, "kept": 5}, "personal": {"collected": 0, "kept": 1}}
    assert read(tmp_path, "personal")["stooq:AAPL.US"]["event_time"] == "2026-12-04T21:00:00Z"
    assert go(tmp_path, down, now=NOW + dt.timedelta(days=9))["feeds"]["personal"]["kept"] == 0


def test_a_title_no_longer_wanted_leaves_the_feed(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    go(tmp_path, Web())
    want(tmp_path, "garden", [])
    go(tmp_path, Web())
    assert read(tmp_path, "personal") == {}


@pytest.mark.parametrize("over", [{"v": 2}, {"topic": "x"}, {"refs": "stooq:A.US"}])
def test_wants_it_cannot_use_are_said(tmp_path, over):
    want(tmp_path, "garden", **{"refs": ["stooq:A.US"], **over})
    want(tmp_path, "pond", ["binance:BTC/USDT", 3, "../x", "stooq:A.US&x=1"])
    refs, faults = feed.read_wants(tmp_path, "marche/cours")
    assert refs == ["binance:BTC/USDT"] and list(faults) == ["garden"]


def test_a_record_never_enters_the_feed_of_another_right_of_use(tmp_path):
    with pytest.raises(ValueError, match="another right of use"):
        feed.write_feed(tmp_path, "open", "marche/cours", [{"record_id": "x", "usage": "personal"}], NOW)


def test_a_run_is_read_again_without_the_network(tmp_path, monkeypatch, capsys):
    want(tmp_path, "garden", ["stooq:AAPL.US", "binance:BTC/USDT"])
    go(tmp_path, Web())
    before = (tmp_path / FEED.format("personal")).read_bytes()
    want(tmp_path, "garden", [])
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    monkeypatch.setattr(raw, "http_get", lambda url: pytest.fail("the network"))
    assert cli.main(["replay", "20261205T060000Z"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["faults"] == {} and {r["ref"]: r for r in said["records"]["personal"]} == {
        r["ref"]: r for r in json.loads(before)["records"]}
    assert (tmp_path / FEED.format("personal")).read_bytes() == before
    next((tmp_path / "etl" / "raw" / "20261205T060000Z").glob("0000.bin")).write_bytes(b"changed")
    assert cli.main(["replay", "20261205T060000Z"]) == 0
    assert "not the answer that was kept" in capsys.readouterr().out
    assert cli.main(["replay", "../x"]) == 2


def test_the_sources_are_asked_slowly(tmp_path):
    want(tmp_path, "garden", ["stooq:A.US", "stooq:B.US", "stooq:C.US"])
    waits = []
    run(tmp_path, live(tmp_path, Web(), waits=waits), NOW, {"AQUEDUC_STOOQ_KEY": KEY})
    assert waits == [1.0, 1.0]


def test_the_command_says_what_is_missing(tmp_path, monkeypatch, capsys):
    for value, why in ((None, "not set"), ("x", "full path"), (str(tmp_path / "no"), "does not exist")):
        monkeypatch.delenv("HUB_DATA", raising=False)
        if value:
            monkeypatch.setenv("HUB_DATA", value)
        assert cli.main(["run"]) == 2 and why in capsys.readouterr().err


def test_the_command_runs_once_and_says_a_run_that_gave_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    monkeypatch.setattr(cli, "Live", lambda root, now: live(root, Web(), now))
    assert cli.main(["run"]) in (0, 1)
    assert cli.main(["wants"]) == 0
    down = Web(**{"ecb.europa.eu": raw.FetchError("down")})
    monkeypatch.setattr(cli, "Live", lambda root, now: live(root, down, now))
    capsys.readouterr()
    assert cli.main(["run"]) == 1 and json.loads(capsys.readouterr().out)["faults"] == {"ecb": "down"}


@pytest.mark.skipif(os.name == "nt", reason="file modes")
def test_what_is_written_is_its_owner_s_alone(tmp_path):
    want(tmp_path, "garden", ["binance:BTC/USDT"])
    go(tmp_path, Web())
    assert {p.stat().st_mode & 0o077 for p in (tmp_path / "etl").rglob("*") if p.is_file()} == {0}


@pytest.mark.parametrize(("error", "why", "stop"), [
    (urllib.error.HTTPError(f"https://x.y/?apikey={KEY}", 429, "x", {}, None), "x.y: HTTP 429", True),
    (urllib.error.HTTPError(f"https://x.y/?apikey={KEY}", 500, "x", {}, None), "x.y: HTTP 500", False),
    (urllib.error.URLError(TimeoutError(KEY)), "x.y: TimeoutError", False)])
def test_a_network_error_never_says_the_key(monkeypatch, error, why, stop):
    def fail(*a, **k):
        raise error
    monkeypatch.setattr(raw.urllib.request, "urlopen", fail)
    with pytest.raises(raw.FetchError) as e:
        raw.http_get(f"https://x.y/?apikey={KEY}")
    assert (str(e.value), e.value.stop, e.value.__cause__) == (why, stop, None)


class Answer(io.BytesIO):
    def __init__(self, body, **headers):
        super().__init__(body)
        self.headers = {k.replace("_", "-"): v for k, v in headers.items()}


def test_an_answer_compressed_without_being_asked_is_opened(monkeypatch):
    said = [gzip.compress(b"{}"), b"not compressed", gzip.compress(b"0" * 100)]
    monkeypatch.setattr(raw.urllib.request, "urlopen", lambda *a, **k: Answer(said.pop(0), Content_Encoding="gzip"))
    assert raw.http_get("https://x.y/") == b"{}"
    with pytest.raises(raw.FetchError, match="x.y: error"):
        raw.http_get("https://x.y/")
    monkeypatch.setattr(raw, "MAX_BYTES", 50)
    with pytest.raises(raw.FetchError, match="more than 50"):
        raw.http_get("https://x.y/")


def test_an_answer_too_large_or_not_https_is_refused(monkeypatch):
    monkeypatch.setattr(raw, "MAX_BYTES", 3)
    monkeypatch.setattr(raw.urllib.request, "urlopen", lambda *a, **k: Answer(b"12345"))
    with pytest.raises(raw.FetchError, match="more than 3"):
        raw.http_get("https://x.y/")
    with pytest.raises(raw.FetchError, match="not https"):
        raw.http_get("http://x.y/")


COLUMNS = ("TradingDateTime,MifidInstrumentID,MifidPrice,MifidPriceNotation,MifidCurrency,MmtMarketMechanism,"
           "MmtNegotiationIndicator,MmtModificationIndicator,MmtBenchMarkIndicator,MmtContributionToPrice,Venue,MissingPrice")
ISIN = "FR0000000001"


def trade(at, price, isin=ISIN, **over):
    row = {"TradingDateTime": at, "MifidInstrumentID": isin, "MifidPrice": price, "MifidPriceNotation": "MONE",
           "MifidCurrency": "EUR", "MmtMarketMechanism": "1", "MmtNegotiationIndicator": "-",
           "MmtModificationIndicator": "-", "MmtBenchMarkIndicator": "-", "MmtContributionToPrice": "-",
           "Venue": "XPAR", "MissingPrice": "", **over}
    return ",".join(f'"{row[c]}"' for c in COLUMNS.split(","))


def trades(*rows):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Trades.csv", "(c) a notice, with commas\n\n" + "\n\n".join([COLUMNS, *rows]) + "\n")
    return out.getvalue()


def test_the_euronext_close_is_the_last_ordinary_trade_of_a_day_that_is_over(tmp_path):
    want(tmp_path, "garden", [f"euronext:PAR.{ISIN}"])
    late = "2026-12-04T16:50:00.000000Z"
    web = Web(EQUITIES=trades(
        trade("2026-12-04T16:35:10.500000Z", "12.50"), trade("2026-12-04T09:00:00.000000Z", "11"),
        trade("2026-12-03T16:35:00.000000Z", "10"), trade(late, "99", MmtMarketMechanism="4"),
        trade(late, "98", MmtNegotiationIndicator="NLIQ"), trade(late, "97", MmtModificationIndicator="CANC"),
        trade(late, "96", Venue="XMLX"), trade(late, "95", isin="FR0000000002")))
    assert go(tmp_path, web)["faults"] == {}
    close = read(tmp_path, "personal")[f"euronext:PAR.{ISIN}"]
    assert (close["price"], close["currency"], close["event_time"]) == (12.5, "EUR", "2026-12-04T16:35:10Z")
    assert f"euronext:PAR.{ISIN}" not in read(tmp_path, "open")
    assert not [u for u in web.urls if "ETFS_FUNDS" in u]


@pytest.mark.parametrize(("hour", "price"), [((14, 0), 10), ((17, 14), 10), ((17, 15), 12)])
def test_a_euronext_day_still_trading_is_not_a_close(tmp_path, hour, price):
    want(tmp_path, "garden", [f"euronext:PAR.{ISIN}"])
    web = Web(EQUITIES=trades(trade("2026-12-03T16:35:00.000000Z", "10"), trade("2026-12-04T13:00:00.000000Z", "12")))
    go(tmp_path, web, now=dt.datetime(2026, 12, 4, *hour, tzinfo=dt.UTC))
    assert read(tmp_path, "personal")[f"euronext:PAR.{ISIN}"]["price"] == price


def test_a_fund_is_looked_for_in_the_second_file(tmp_path):
    want(tmp_path, "garden", [f"euronext:PAR.{ISIN}", "euronext:PAR.LU0000000002", "euronext:XXX.FR0000000001"])
    web = Web(EQUITIES=trades(trade("2026-12-04T16:35:00.000000Z", "12")),
              ETFS_FUNDS=trades(trade("2026-12-04T16:35:00.000000Z", "55", isin="LU0000000002")))
    assert list(go(tmp_path, web)["faults"]) == ["euronext:XXX.FR0000000001"]
    assert read(tmp_path, "personal")["euronext:PAR.LU0000000002"]["price"] == 55


@pytest.mark.parametrize(("said", "asked"), [
    ("<html>", 2), (trades().replace(b"PK", b"XX"), 2), (raw.FetchError("marketdata.euronext.com: HTTP 404"), 2),
    (raw.FetchError("marketdata.euronext.com: HTTP 403", stop=True), 1), (trades(), 2),
    (trades(trade("2026-12-04T16:35:00.000000Z", "0")), 2)])
def test_a_euronext_file_without_a_close_gives_no_price(tmp_path, said, asked):
    want(tmp_path, "garden", [f"euronext:PAR.{ISIN}"])
    web = Web(euronext=said)
    assert list(go(tmp_path, web)["faults"]) == [f"euronext:PAR.{ISIN}"]
    assert len([u for u in web.urls if "euronext" in u]) == asked and read(tmp_path, "personal") == {}
